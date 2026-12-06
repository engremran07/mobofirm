"""Firmware pages: real view/download totals, last update, share component and social meta."""

from __future__ import annotations

import re
from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.firmwares.models import Brand, Model, OfficialFirmware
from apps.firmwares.tasks import cleanup_old_tracking_data
from apps.firmwares.tracking_models import FirmwareDownloadAttempt, FirmwareView
from apps.firmwares.tracking_privacy import daily_identifier_hash
from apps.users.models import CustomUser

SITE = "https://example.org"
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) Firefox/130.0"


@override_settings(SITE_URL=SITE)
class FirmwareStatsAndShareTests(TestCase):
    """Firmware stats and share tests."""

    def setUp(self):
        self.brand = Brand.objects.create(name="Stat Brand", slug="stat-brand")
        self.model = Model.objects.create(
            brand=self.brand, name="Stat Phone", slug="stat-phone", model_code="ST-1"
        )
        self.firmware = OfficialFirmware.objects.create(
            original_file_name="stat.zip",
            stored_file_path="/firmware/stat.zip",
            file_size=1024,
            build_number="STAT.240101",
            brand=self.brand,
            model=self.model,
            is_verified=True,
        )
        OfficialFirmware.objects.filter(pk=self.firmware.pk).update(
            view_count=1234,
            download_count=56,
            updated_at=timezone.now() - timedelta(days=3),
        )
        self.firmware.refresh_from_db()
        self.url = reverse(
            "firmwares:firmware_detail", args=["official", self.firmware.pk]
        )

    def fetch(self, url=None, client=None, **extra):
        """Fetch."""
        return (client or self.client).get(
            url or self.url, HTTP_USER_AGENT=BROWSER_UA, **extra
        )

    # -- totals and last update -------------------------------------------------
    def test_detail_shows_the_stored_totals_and_the_last_update(self):
        """Detail shows the stored totals and the last update."""
        response = self.fetch()

        # The visit itself is counted before the page is rendered.
        self.assertContains(response, 'title="1235 views"')
        self.assertContains(response, 'title="56 downloads"')
        self.assertContains(response, "1.2k")
        self.assertContains(
            response,
            f'<time datetime="{self.firmware.updated_at.isoformat()}"',
        )
        self.assertContains(response, "Last updated")

    def test_listing_cards_show_views_downloads_and_update(self):
        """Listing cards show views downloads and update."""
        response = self.client.get(
            reverse("firmwares:model_detail", args=[self.brand.slug, self.model.slug]),
            HTTP_USER_AGENT=BROWSER_UA,
        )

        self.assertContains(response, 'title="1234 views"')
        self.assertContains(response, 'title="56 downloads"')
        self.assertContains(response, "Updated")

    def test_stats_api_and_page_report_the_same_numbers(self):
        """Stats API and page report the same numbers."""
        self.fetch()
        stats = self.client.get(
            reverse("firmwares:api_firmware_stats", args=["official", self.firmware.pk])
        ).json()

        self.assertEqual(stats, {"views": 1235, "downloads": 56})

    def test_views_download_counts_are_separate_fields(self):
        """Views download counts are separate fields."""
        self.fetch()
        self.firmware.refresh_from_db()

        self.assertEqual(self.firmware.view_count, 1235)
        self.assertEqual(self.firmware.download_count, 56)

    # -- counting rules ---------------------------------------------------------
    def test_each_new_visitor_counts_once_and_repeat_views_do_not(self):
        """Each new visitor counts once and repeat views do not."""
        first, second = Client(), Client()

        for client in (first, first, second, second, first):
            self.fetch(client=client)

        self.firmware.refresh_from_db()
        self.assertEqual(self.firmware.view_count, 1236)
        self.assertEqual(FirmwareView.objects.count(), 2)

    def test_view_logs_store_day_scoped_hashes_instead_of_raw_identifiers(self):
        """View logs store day scoped hashes instead of raw identifiers."""
        ip_address = "203.0.113.42"

        self.fetch(REMOTE_ADDR=ip_address)

        view = FirmwareView.objects.get()
        day = timezone.localdate()
        self.assertEqual(
            view.ip_hash,
            daily_identifier_hash(ip_address, kind="ip", day=day),
        )
        self.assertEqual(
            view.user_agent_hash,
            daily_identifier_hash(BROWSER_UA, kind="user_agent", day=day),
        )
        self.assertNotEqual(view.ip_hash, ip_address)

    def test_tracking_cleanup_keeps_recent_rows_and_removes_rows_over_ninety_days(self):
        """Tracking cleanup keeps recent rows and removes rows over ninety days."""
        now = timezone.now()
        recent_view = FirmwareView.log_view(
            self.firmware, session_key="recent-retention-test"
        )
        old_view = FirmwareView.log_view(
            self.firmware, session_key="old-retention-test"
        )
        FirmwareView.objects.filter(pk=old_view.pk).update(
            viewed_at=now - timedelta(days=91)
        )

        content_type = ContentType.objects.get_for_model(self.firmware)
        recent_attempt = FirmwareDownloadAttempt.objects.create(
            content_type=content_type,
            object_id=self.firmware.pk,
        )
        old_attempt = FirmwareDownloadAttempt.objects.create(
            content_type=content_type,
            object_id=self.firmware.pk,
        )
        FirmwareDownloadAttempt.objects.filter(pk=old_attempt.pk).update(
            initiated_at=now - timedelta(days=91)
        )

        result = cleanup_old_tracking_data()

        self.assertEqual(result["views_deleted"], 1)
        self.assertEqual(result["downloads_deleted"], 1)
        self.assertTrue(FirmwareView.objects.filter(pk=recent_view.pk).exists())
        self.assertTrue(
            FirmwareDownloadAttempt.objects.filter(pk=recent_attempt.pk).exists()
        )

    def test_the_increment_is_one_atomic_relative_update(self):
        """The increment is one atomic relative update."""
        with CaptureQueriesContext(connection) as queries:
            self.fetch()

        updates = [
            query["sql"]
            for query in queries.captured_queries
            if query["sql"].startswith('UPDATE "firmwares_officialfirmware"')
        ]
        self.assertEqual(len(updates), 1, updates)
        self.assertRegex(
            updates[0],
            r'"view_count" = \("firmwares_officialfirmware"."view_count" \+ 1\)',
        )

    def test_counting_a_view_never_touches_the_update_time(self):
        """Counting a view never touches the update time."""
        before = self.firmware.updated_at

        self.fetch()
        self.firmware.refresh_from_db()

        self.assertEqual(self.firmware.updated_at, before)

    def test_unapproved_firmware_is_not_visible_or_counted_even_for_staff(self):
        """Unapproved firmware is not visible or counted even for staff."""
        hidden = OfficialFirmware.objects.create(
            original_file_name="hidden.zip",
            stored_file_path="/firmware/hidden.zip",
            brand=self.brand,
            model=self.model,
            is_verified=False,
        )
        staff = CustomUser.objects.create_superuser(
            username="stat-staff", email="stat-staff@example.test"
        )
        client = Client()
        client.force_login(staff)

        response = self.fetch(
            reverse("firmwares:firmware_detail", args=["official", hidden.pk]),
            client=client,
        )

        self.assertEqual(response.status_code, 404)
        hidden.refresh_from_db()
        self.assertEqual(hidden.view_count, 0)
        self.assertFalse(FirmwareView.objects.filter(object_id=hidden.pk).exists())

    # -- share component and social meta -----------------------------------------
    def test_detail_offers_the_shared_component_with_the_canonical_url(self):
        """Detail offers the shared component with the canonical URL."""
        html = self.fetch().content.decode()
        canonical = f"{SITE}{self.url}"

        self.assertIn(f'data-share-url="{canonical}"', html)
        self.assertIn(f'data-copy="{canonical}"', html)
        self.assertIn("Share this firmware", html)
        for network in ("X", "Facebook", "WhatsApp", "Telegram", "LinkedIn", "Email"):
            self.assertRegex(
                html, rf'class="share__link"[^>]*>(?:<i[^>]*></i>){network}'
            )
        self.assertIn(
            "x.com/intent/post?url=https%3A%2F%2Fexample.org%2Ffirmwares", html
        )
        self.assertEqual(html.count('rel="noopener noreferrer"'), 5)

    def test_download_page_shares_the_detail_page_never_a_token_url(self):
        """Download page shares the detail page never a token URL."""
        response = self.fetch(
            reverse("firmwares:firmware_download", args=["official", self.firmware.pk])
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn(f'data-share-url="{SITE}{self.url}"', html)
        shared = re.search(r'data-share-url="([^"]*)"', html)
        self.assertIsNotNone(shared)
        self.assertNotIn("token=", shared.group(1) if shared else "")
        self.assertContains(response, 'title="56 downloads"')

    def test_detail_head_has_open_graph_and_twitter_metadata(self):
        """Detail head has open graph and twitter metadata."""
        html = self.fetch().content.decode()

        self.assertRegex(html, r'<meta property="og:title" content="[^"]*Stat Phone')
        self.assertIn(f'<meta property="og:url" content="{SITE}{self.url}">', html)
        self.assertIn('<meta property="og:type"', html)
        self.assertRegex(html, r'<meta name="twitter:card" content="[^"]+"')
        self.assertIn(f'<link rel="canonical" href="{SITE}{self.url}">', html)

    # -- admin --------------------------------------------------------------------
    def test_admin_list_has_sortable_view_download_and_update_columns(self):
        """Admin list has sortable view download and update columns."""
        admin_user = CustomUser.objects.create_superuser(
            username="stat-admin", email="stat-admin@example.test"
        )
        client = Client()
        client.force_login(admin_user)
        changelist = reverse("admin:firmwares_officialfirmware_changelist")

        response = client.get(changelist)

        self.assertEqual(response.status_code, 200)
        for header in ("Download count", "View count", "Updated at"):
            self.assertContains(response, header)
        columns = list(response.context["cl"].list_display)
        for field in ("view_count", "download_count", "updated_at"):
            ordered = client.get(changelist, {"o": str(columns.index(field) + 1)})
            self.assertEqual(ordered.status_code, 200, field)
