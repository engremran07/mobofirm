"""Tests for download flow."""

from __future__ import annotations

import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.http import StreamingHttpResponse
from django.http.response import HttpResponseBase
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.firmwares.download_service import countdown_remaining, sign_token
from apps.firmwares.models import (
    AdGateLog,
    Brand,
    DownloadSession,
    DownloadToken,
    EngineeringFirmware,
    FirmwareSourceType,
    Model,
    ModifiedFirmware,
    OfficialFirmware,
    OtherFirmware,
    ReadbackFirmware,
    UnclassifiedFirmware,
)
from apps.firmwares.tracking_models import FirmwareDownloadAttempt
from apps.firmwares.tracking_privacy import daily_identifier_hash
from apps.shop.models import PackageTier, WindowKind
from apps.site_settings.models import SiteSettings
from apps.users.models import CustomUser

CONTENT = b"signed-firmware-bytes"
TYPE_MODELS = {
    "official": OfficialFirmware,
    "engineering": EngineeringFirmware,
    "readback": ReadbackFirmware,
    "modified": ModifiedFirmware,
    "other": OtherFirmware,
    "unclassified": UnclassifiedFirmware,
}


def streamed_body(response: HttpResponseBase) -> bytes:
    """Return streamed body."""
    if not isinstance(response, StreamingHttpResponse):
        raise TypeError("The response was expected to stream a file.")
    return response.getvalue()


@override_settings(
    FIRMWARE_DOWNLOAD_GATE_ENABLED=True,
    FIRMWARE_DOWNLOAD_COUNTDOWN_SECONDS=10,
    FIRMWARE_DOWNLOAD_AD_GATE_ENABLED=False,
    FIRMWARE_DOWNLOAD_AD_GATE_SECONDS=30,
    FIRMWARE_DOWNLOAD_TOKEN_EXPIRY_MINUTES=30,
    FIRMWARE_DOWNLOAD_REQUIRE_LOGIN=False,
    FIRMWARE_DOWNLOAD_MAX_PER_DAY=0,
    FIRMWARE_DOWNLOAD_HOTLINK_PROTECTION=False,
    FIRMWARE_DOWNLOAD_LINK_TTL_SECONDS=600,
    DEBUG=True,
)
class DownloadFlowTestCase(TestCase):
    """Download flow test case."""

    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.root = Path(storage.name)
        override = override_settings(FIRMWARE_STORAGE_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)

        self.brand = Brand.objects.create(name="Flow Brand", slug="flow-brand")
        self.model = Model.objects.create(
            brand=self.brand, name="Flow Phone", slug="flow-phone"
        )
        self.client = Client()

    def make_firmware(self, kind="official", name="flow.zip", **extra):
        """Make firmware."""
        path = self.root / self.brand.slug / kind / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(CONTENT)
        values = {
            "original_file_name": name,
            "stored_file_path": str(path),
            "brand": self.brand,
            "model": self.model,
            "is_verified": True,
            "file_size": len(CONTENT),
        }
        values.update(extra)
        return TYPE_MODELS[kind].objects.create(**values)

    def urls(self, firmware, kind="official"):
        """Return URLs."""
        params = {"firmware_type": kind, "firmware_id": str(firmware.pk)}
        return {
            "page": reverse("firmwares:firmware_download", kwargs=params),
            "start": reverse("firmwares:firmware_download_start", kwargs=params),
            "ad": reverse("firmwares:firmware_ad_gate_complete", kwargs=params),
            "timer": reverse("firmwares:firmware_download_timer", kwargs=params),
            "detail": reverse("firmwares:firmware_detail", kwargs=params),
        }

    def open_page(self, firmware, kind="official", client=None):
        """Open page."""
        client = client or self.client
        response = client.get(self.urls(firmware, kind)["page"])
        self.assertEqual(response.status_code, 200)
        return response

    def post_start(self, firmware, response, kind="official", client=None, **extra):
        """Post start."""
        data = {
            "token": response.context["download_token"],
            "sig": response.context["download_signature"],
        }
        data.update(extra)
        return (client or self.client).post(self.urls(firmware, kind)["start"], data)

    def post_timer(self, firmware, response, *, visible, kind="official", client=None):
        """Post timer."""
        return (client or self.client).post(
            self.urls(firmware, kind)["timer"],
            {
                "token": response.context["download_token"],
                "sig": response.context["download_signature"],
                "visible": str(visible).lower(),
            },
        )

    def age_token(self, token, seconds):
        """Return age token."""
        now = timezone.now()
        DownloadToken.objects.filter(token=token).update(
            created_at=now - timedelta(seconds=seconds),
            countdown_paused_at=None,
            countdown_paused_milliseconds=0,
            countdown_heartbeat_at=now,
        )


class TypedTokenTests(DownloadFlowTestCase):
    """Typed token tests."""

    def test_download_page_works_for_every_firmware_category(self):
        """Download page works for every firmware category."""
        for kind in TYPE_MODELS:
            with self.subTest(kind=kind):
                firmware = self.make_firmware(kind, f"{kind}.zip")

                response = self.open_page(firmware, kind)

                token = DownloadToken.objects.get(
                    token=response.context["download_token"]
                )
                self.assertEqual(token.object_id, firmware.pk)
                self.assertEqual(token.firmware, firmware)
                self.assertEqual(token.content_type.model, f"{kind}firmware")
                self.assertEqual(list(firmware.download_tokens), [token])

    def test_countdown_pauses_while_hidden_and_resumes_with_saved_time(self):
        """Countdown pauses while hidden and resumes with saved time."""
        firmware = self.make_firmware()
        page = self.open_page(firmware)
        started = self.post_timer(firmware, page, visible=True)
        self.assertEqual(started.status_code, 200)

        token = DownloadToken.objects.get(token=page.context["download_token"])
        now = timezone.now()
        DownloadToken.objects.filter(pk=token.pk).update(
            created_at=now - timedelta(seconds=8),
            countdown_paused_at=None,
            countdown_paused_milliseconds=0,
            countdown_heartbeat_at=now,
        )
        hidden_at = now + timedelta(seconds=1)
        with patch(
            "apps.firmwares.download_service.timezone.now", return_value=hidden_at
        ):
            paused = self.post_timer(firmware, page, visible=False)

        self.assertEqual(paused.status_code, 200)
        self.assertEqual(paused.json()["remaining_seconds"], 1)
        token.refresh_from_db()
        self.assertIsNotNone(token.countdown_paused_at)
        with patch(
            "apps.firmwares.download_service.timezone.now",
            return_value=hidden_at + timedelta(seconds=30),
        ):
            self.assertEqual(countdown_remaining(token), 1)

        resumed_at = hidden_at + timedelta(seconds=30)
        with patch(
            "apps.firmwares.download_service.timezone.now", return_value=resumed_at
        ):
            resumed = self.post_timer(firmware, page, visible=True)

        self.assertEqual(resumed.status_code, 200)
        self.assertEqual(resumed.json()["remaining_seconds"], 1)
        token.refresh_from_db()
        self.assertIsNone(token.countdown_paused_at)
        with patch(
            "apps.firmwares.download_service.timezone.now",
            return_value=resumed_at + timedelta(milliseconds=1100),
        ):
            self.assertEqual(countdown_remaining(token), 0)

    def test_countdown_timer_rejects_another_anonymous_browser(self):
        """Countdown timer rejects another anonymous browser."""
        firmware = self.make_firmware()
        page = self.open_page(firmware)
        other_browser = Client()

        response = self.post_timer(firmware, page, visible=True, client=other_browser)

        self.assertEqual(response.status_code, 403)

    def test_expired_countdown_token_returns_gone(self):
        """Expired countdown token returns gone."""
        firmware = self.make_firmware()
        page = self.open_page(firmware)
        DownloadToken.objects.filter(token=page.context["download_token"]).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        response = self.post_timer(firmware, page, visible=True)

        self.assertEqual(response.status_code, 410)
        self.assertEqual(response.json()["ok"], False)

    def test_repeated_page_loads_reuse_the_live_token(self):
        """Repeated page loads reuse the live token."""
        firmware = self.make_firmware()

        first = self.open_page(firmware)
        second = self.open_page(firmware)

        self.assertEqual(
            first.context["download_token"], second.context["download_token"]
        )
        self.assertEqual(DownloadToken.objects.count(), 1)

    def test_a_token_cannot_be_used_for_a_different_firmware(self):
        """A token cannot be used for a different firmware."""
        first = self.make_firmware(name="first.zip")
        second = self.make_firmware(name="second.zip")
        response = self.open_page(first)
        self.age_token(response.context["download_token"], 60)

        result = self.post_start(second, response)

        self.assertRedirects(
            result, self.urls(second)["page"], fetch_redirect_response=False
        )
        token = DownloadToken.objects.get()
        self.assertEqual(token.status, DownloadToken.Status.ACTIVE)

    def test_unreviewed_or_inactive_firmware_is_never_downloadable(self):
        """Unreviewed or inactive firmware is never downloadable."""
        hidden = self.make_firmware(name="hidden.zip", is_verified=False)
        inactive = self.make_firmware(name="inactive.zip", is_active=False)

        for firmware in (hidden, inactive):
            urls = self.urls(firmware)
            self.assertEqual(self.client.get(urls["page"]).status_code, 404)
            self.assertEqual(
                self.client.post(urls["start"], {"token": "x", "sig": "y"}).status_code,
                404,
            )
            self.assertEqual(self.client.get(urls["detail"]).status_code, 404)
        self.assertFalse(DownloadToken.objects.exists())


class CountdownAndReplayTests(DownloadFlowTestCase):
    """Countdown and replay tests."""

    def test_start_before_the_countdown_is_refused_and_keeps_the_token(self):
        """Start before the countdown is refused and keeps the token."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        self.assertGreater(response.context["remaining_seconds"], 0)
        self.assertFalse(response.context["can_start"])

        early = self.post_start(firmware, response)

        self.assertRedirects(
            early, self.urls(firmware)["page"], fetch_redirect_response=False
        )
        token = DownloadToken.objects.get()
        self.assertEqual(token.status, DownloadToken.Status.ACTIVE)
        self.assertFalse(DownloadSession.objects.exists())
        firmware.refresh_from_db()
        self.assertEqual(firmware.download_count, 0)

    def test_start_after_the_countdown_redirects_to_a_signed_link_once(self):
        """Start after the countdown redirects to a signed link once."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        self.age_token(response.context["download_token"], 11)

        ip_address = "203.0.113.43"
        user_agent = "Firmware download test agent"
        started = self.client.post(
            self.urls(firmware)["start"],
            {
                "token": response.context["download_token"],
                "sig": response.context["download_signature"],
            },
            REMOTE_ADDR=ip_address,
            HTTP_USER_AGENT=user_agent,
        )

        self.assertEqual(started.status_code, 302)
        self.assertIn("/firmwares/serve/", started["Location"])
        token = DownloadToken.objects.get()
        self.assertEqual(token.status, DownloadToken.Status.USED)
        self.assertIsNotNone(token.used_at)
        self.assertEqual(DownloadSession.objects.filter(token=token).count(), 1)
        firmware.refresh_from_db()
        self.assertEqual(firmware.download_count, 1)
        self.assertEqual(
            FirmwareDownloadAttempt.objects.filter(object_id=firmware.pk).count(), 1
        )
        attempt = FirmwareDownloadAttempt.objects.get(object_id=firmware.pk)
        self.assertEqual(
            attempt.ip_hash,
            daily_identifier_hash(ip_address, kind="ip", day=timezone.localdate()),
        )
        self.assertNotEqual(attempt.ip_hash, ip_address)

        replay = self.post_start(firmware, response)

        self.assertRedirects(
            replay, self.urls(firmware)["page"], fetch_redirect_response=False
        )
        firmware.refresh_from_db()
        self.assertEqual(firmware.download_count, 1)
        self.assertEqual(DownloadSession.objects.count(), 1)

    @override_settings(FIRMWARE_DOWNLOAD_GATE_ENABLED=False)
    def test_countdown_is_skipped_when_the_gate_is_disabled(self):
        """Countdown is skipped when the gate is disabled."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)

        started = self.post_start(firmware, response)

        self.assertEqual(started.status_code, 302)

    def test_bad_signature_does_not_consume_the_token(self):
        """Bad signature does not consume the token."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        self.age_token(response.context["download_token"], 60)

        result = self.post_start(firmware, response, sig="0" * 64)

        self.assertEqual(result.status_code, 302)
        self.assertEqual(
            DownloadToken.objects.get().status, DownloadToken.Status.ACTIVE
        )

    def test_expired_tokens_are_refused_and_marked_expired(self):
        """Expired tokens are refused and marked expired."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        DownloadToken.objects.update(expires_at=timezone.now() - timedelta(minutes=1))

        result = self.post_start(firmware, response)

        self.assertEqual(result.status_code, 302)
        self.assertEqual(
            DownloadToken.objects.get().status, DownloadToken.Status.EXPIRED
        )


class ServeLocalFileTests(DownloadFlowTestCase):
    """Serve local file tests."""

    def consume(self, firmware, kind="official", client=None):
        """Return consume."""
        response = self.open_page(firmware, kind, client)
        self.age_token(response.context["download_token"], 60)
        started = self.post_start(firmware, response, kind, client)
        self.assertEqual(started.status_code, 302)
        return started["Location"], response.context["download_token"]

    def test_signed_link_streams_the_file_and_records_delivery(self):
        """Signed link streams the file and records delivery."""
        firmware = self.make_firmware()
        location, token_value = self.consume(firmware)

        served = self.client.get(location)

        self.assertEqual(served.status_code, 200)
        self.assertEqual(streamed_body(served), CONTENT)
        self.assertIn("attachment", served["Content-Disposition"])
        session = DownloadSession.objects.get(token__token=token_value)
        self.assertEqual(session.status, DownloadSession.Status.COMPLETED)
        self.assertEqual(session.bytes_delivered, len(CONTENT))
        self.assertIsNotNone(session.released_at)
        attempt = FirmwareDownloadAttempt.objects.get(object_id=firmware.pk)
        self.assertEqual(attempt.status, "completed")
        self.assertEqual(attempt.bytes_transferred, len(CONTENT))

    def test_every_category_is_downloadable(self):
        """Every category is downloadable."""
        for kind in TYPE_MODELS:
            with self.subTest(kind=kind):
                firmware = self.make_firmware(kind, f"served-{kind}.zip")
                browser = Client()
                location, _token = self.consume(firmware, kind, browser)
                served = browser.get(location)
                self.assertEqual(streamed_body(served), CONTENT)

    def test_link_for_an_unconsumed_token_is_refused(self):
        """Link for an unconsumed token is refused."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        token = response.context["download_token"]
        # A hand-signed link must not bypass the countdown for an ACTIVE token.
        from apps.firmwares.download_service import generate_signed_url

        link = generate_signed_url(firmware, DownloadToken.objects.get(token=token))
        if link is None:
            self.fail("A stored firmware should produce a signed link.")

        self.assertEqual(self.client.get(link).status_code, 404)

    def test_tampered_or_expired_links_are_refused(self):
        """Tampered or expired links are refused."""
        firmware = self.make_firmware()
        other = self.make_firmware(name="other.zip")
        location, _token = self.consume(firmware)
        parts = urlsplit(location)
        query = parse_qs(parts.query)

        wrong_signature = f"{parts.path}?token={query['token'][0]}&exp={query['exp'][0]}&sig={'0' * 64}"
        extended = f"{parts.path}?token={query['token'][0]}&exp={int(query['exp'][0]) + 9999}&sig={query['sig'][0]}"
        other_path = location.replace(str(firmware.pk), str(other.pk))

        for url in (wrong_signature, extended, other_path, parts.path):
            with self.subTest(url=url[:60]):
                self.assertEqual(self.client.get(url).status_code, 404)

    @override_settings(FIRMWARE_DOWNLOAD_LINK_TTL_SECONDS=-5)
    def test_expired_ttl_link_is_refused(self):
        """Expired TTL link is refused."""
        firmware = self.make_firmware()
        location, _token = self.consume(firmware)

        self.assertEqual(self.client.get(location).status_code, 404)

    def test_files_outside_the_storage_root_are_never_served(self):
        """Files outside the storage root are never served."""
        with tempfile.TemporaryDirectory() as outside:
            secret = Path(outside) / "secret.zip"
            secret.write_bytes(b"not for download")
            firmware = self.make_firmware(stored_file_path=str(secret))
            response = self.open_page(firmware)
            self.age_token(response.context["download_token"], 60)

            started = self.post_start(firmware, response)

        self.assertRedirects(
            started, self.urls(firmware)["detail"], fetch_redirect_response=False
        )
        self.assertEqual(
            DownloadToken.objects.get().status, DownloadToken.Status.ACTIVE
        )

    def test_relative_traversal_paths_are_never_served(self):
        """Relative traversal paths are never served."""
        firmware = self.make_firmware(stored_file_path="../../etc/passwd")
        response = self.open_page(firmware)
        self.age_token(response.context["download_token"], 60)

        started = self.post_start(firmware, response)

        self.assertRedirects(
            started, self.urls(firmware)["detail"], fetch_redirect_response=False
        )

    def test_relative_paths_inside_the_root_are_resolved_against_it(self):
        """Relative paths inside the root are resolved against it."""
        firmware = self.make_firmware(name="relative.zip")
        relative = Path(firmware.stored_file_path).relative_to(self.root)
        OfficialFirmware.objects.filter(pk=firmware.pk).update(
            stored_file_path=str(relative)
        )
        location, _token = self.consume(firmware)

        served = self.client.get(location)

        self.assertEqual(streamed_body(served), CONTENT)

    @override_settings(DEBUG=False)
    def test_production_uses_x_accel_redirect_under_the_storage_root(self):
        """Production uses x accel redirect under the storage root."""
        firmware = self.make_firmware(name="accel.zip")
        location, _token = self.consume(firmware)

        served = self.client.get(location)

        self.assertEqual(served.status_code, 200)
        self.assertTrue(served["X-Accel-Redirect"].startswith("/protected-firmware/"))
        self.assertTrue(served["X-Accel-Redirect"].endswith("accel.zip"))
        self.assertEqual(served.content, b"")


class ExternalDownloadTests(DownloadFlowTestCase):
    """External download tests."""

    EXTERNAL_URL = "https://downloads.example.invalid/external.zip"

    def make_external(self):
        """Make external."""
        return OfficialFirmware.objects.create(
            original_file_name="external.zip",
            source_type=FirmwareSourceType.EXTERNAL,
            stored_file_path="",
            external_url=self.EXTERNAL_URL,
            brand=self.brand,
            model=self.model,
            file_size=len(CONTENT),
            is_verified=True,
        )

    def set_guest_limits(self, *, files=10, size_gb=10, hours=24):
        """Set guest limits."""
        settings = SiteSettings.get_solo()
        settings.download_guest_external_max_files = files
        settings.download_guest_external_max_size_gb = size_gb
        settings.download_external_window_hours = hours
        settings.save()

    def test_gate_redirects_to_the_external_url_after_token_consumption(self):
        """Gate redirects to the external URL after token consumption."""
        firmware = self.make_external()
        response = self.open_page(firmware)
        self.assertContains(response, "External download")
        self.age_token(response.context["download_token"], 60)

        started = self.post_start(firmware, response)

        self.assertRedirects(started, self.EXTERNAL_URL, fetch_redirect_response=False)
        self.assertEqual(DownloadToken.objects.get().status, DownloadToken.Status.USED)
        firmware.refresh_from_db()
        self.assertEqual(firmware.download_count, 1)
        attempt = FirmwareDownloadAttempt.objects.get()
        self.assertIsNotNone(attempt.external_link_served_at)
        self.assertEqual(attempt.external_link_size_bytes, len(CONTENT))

    def test_external_url_is_not_reachable_before_the_countdown(self):
        """External URL is not reachable before the countdown."""
        firmware = self.make_external()
        response = self.open_page(firmware)

        early = self.post_start(firmware, response)

        self.assertNotEqual(early["Location"], self.EXTERNAL_URL)
        self.assertEqual(
            DownloadToken.objects.get().status, DownloadToken.Status.ACTIVE
        )
        self.assertFalse(
            FirmwareDownloadAttempt.objects.filter(
                external_link_served_at__isnull=False
            ).exists()
        )

    def test_guest_cap_counts_each_served_authorization_including_repeats(self):
        """Guest cap counts each served authorization including repeats."""
        self.set_guest_limits(files=2, size_gb=0)
        firmware = self.make_external()
        previous_token = ""

        for expected_count in (1, 2):
            page = self.open_page(firmware)
            token = page.context["download_token"]
            self.assertNotEqual(token, previous_token)
            self.age_token(token, 60)

            started = self.post_start(firmware, page)

            self.assertRedirects(
                started, self.EXTERNAL_URL, fetch_redirect_response=False
            )
            self.assertEqual(
                FirmwareDownloadAttempt.objects.filter(
                    external_link_served_at__isnull=False
                ).count(),
                expected_count,
            )
            previous_token = token

        blocked = self.client.get(self.urls(firmware)["page"], follow=True)

        self.assertContains(blocked, "up to 2 external links")
        self.assertEqual(
            FirmwareDownloadAttempt.objects.filter(
                external_link_served_at__isnull=False
            ).count(),
            2,
        )

    def test_guest_size_cap_uses_listed_bytes_and_allows_exact_boundary(self):
        """Guest size cap uses listed bytes and allows exact boundary."""
        self.set_guest_limits(files=0, size_gb=1)
        first = self.make_external()
        OfficialFirmware.objects.filter(pk=first.pk).update(file_size=1024**3)
        first.refresh_from_db()
        page = self.open_page(first)
        self.age_token(page.context["download_token"], 60)

        served = self.post_start(first, page)

        self.assertRedirects(served, self.EXTERNAL_URL, fetch_redirect_response=False)
        self.assertEqual(
            FirmwareDownloadAttempt.objects.get().external_link_size_bytes, 1024**3
        )

        second = self.make_external()
        OfficialFirmware.objects.filter(pk=second.pk).update(file_size=1)
        blocked = self.client.get(self.urls(second)["page"], follow=True)

        self.assertContains(blocked, "would exceed the guest limit of 1 GB")
        self.assertEqual(
            FirmwareDownloadAttempt.objects.filter(
                external_link_served_at__isnull=False
            ).count(),
            1,
        )

    def test_guest_links_fall_out_of_the_rolling_window(self):
        """Guest links fall out of the rolling window."""
        self.set_guest_limits(files=1, size_gb=0, hours=24)
        firmware = self.make_external()
        first = self.open_page(firmware)
        self.age_token(first.context["download_token"], 60)
        self.assertRedirects(
            self.post_start(firmware, first),
            self.EXTERNAL_URL,
            fetch_redirect_response=False,
        )
        attempt = FirmwareDownloadAttempt.objects.get()
        attempt.external_link_served_at = timezone.now() - timedelta(hours=25)
        attempt.save(update_fields=["external_link_served_at"])

        next_page = self.open_page(firmware)

        self.assertNotEqual(
            next_page.context["download_token"], first.context["download_token"]
        )

    def test_authenticated_package_cap_counts_repeat_external_downloads(self):
        """Authenticated package cap counts repeat external downloads."""
        PackageTier.objects.create(
            name="Free",
            slug="free",
            is_default=True,
            duration_days=0,
            window=WindowKind.DAY,
            limit_files=100,
            external_downloads_per_window=1,
        )
        user = CustomUser.objects.create_user(
            username="external-member", email="external-member@example.test"
        )
        self.client.force_login(user)
        firmware = self.make_external()
        page = self.open_page(firmware)
        self.age_token(page.context["download_token"], 60)

        started = self.post_start(firmware, page)
        blocked = self.client.get(self.urls(firmware)["page"], follow=True)

        self.assertRedirects(started, self.EXTERNAL_URL, fetch_redirect_response=False)
        self.assertContains(blocked, "Your package allows 1 external download links")
        self.assertEqual(
            FirmwareDownloadAttempt.objects.filter(
                external_link_served_at__isnull=False
            ).count(),
            1,
        )

    @override_settings(FIRMWARE_EXTERNAL_URL_ALLOWED_HOSTS=["other.example.test"])
    def test_a_host_removed_from_the_allowlist_is_no_longer_redirected_to(self):
        """A host removed from the allowlist is no longer redirected to."""
        firmware = self.make_external()
        response = self.open_page(firmware)
        self.age_token(response.context["download_token"], 60)

        started = self.post_start(firmware, response)

        self.assertRedirects(
            started, self.urls(firmware)["detail"], fetch_redirect_response=False
        )
        self.assertEqual(
            DownloadToken.objects.get().status, DownloadToken.Status.ACTIVE
        )

    def test_detail_page_labels_external_downloads(self):
        """Detail page labels external downloads."""
        firmware = self.make_external()

        response = self.client.get(self.urls(firmware)["detail"])

        self.assertContains(response, "External download")
        self.assertContains(response, "downloads.example.invalid")


@override_settings(FIRMWARE_DOWNLOAD_AD_GATE_ENABLED=True)
class AdGateTests(DownloadFlowTestCase):
    """Ad gate tests."""

    def test_start_requires_the_ad_gate_even_after_the_countdown(self):
        """Start requires the ad gate even after the countdown."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        self.assertTrue(response.context["ad_required"])
        self.age_token(response.context["download_token"], 11)

        blocked = self.post_start(firmware, response)

        self.assertRedirects(
            blocked, self.urls(firmware)["page"], fetch_redirect_response=False
        )
        self.assertEqual(
            DownloadToken.objects.get().status, DownloadToken.Status.ACTIVE
        )

    def test_ad_gate_cannot_be_completed_early(self):
        """Ad gate cannot be completed early."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        data = {
            "token": response.context["download_token"],
            "sig": response.context["download_signature"],
        }

        early = self.client.post(
            self.urls(firmware)["ad"], data, HTTP_ACCEPT="application/json"
        )

        self.assertEqual(early.status_code, 400)
        self.assertFalse(DownloadToken.objects.get().ad_gate_completed)
        self.assertFalse(AdGateLog.objects.exists())

    def test_completed_ad_gate_unlocks_the_download_and_is_logged_once(self):
        """Completed ad gate unlocks the download and is logged once."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        token = response.context["download_token"]
        self.age_token(token, 40)
        data = {"token": token, "sig": response.context["download_signature"]}

        done = self.client.post(
            self.urls(firmware)["ad"], data, HTTP_ACCEPT="application/json"
        )
        again = self.client.post(
            self.urls(firmware)["ad"], data, HTTP_ACCEPT="application/json"
        )
        started = self.post_start(firmware, response)

        self.assertEqual(done.json(), {"ok": True})
        self.assertEqual(again.json(), {"ok": True})
        self.assertEqual(started.status_code, 302)
        self.assertEqual(AdGateLog.objects.count(), 1)
        log = AdGateLog.objects.get()
        self.assertEqual(log.token.token, token)
        self.assertEqual(log.session, DownloadSession.objects.get())

    def test_form_post_to_the_ad_gate_redirects_back_to_the_page(self):
        """Form post to the ad gate redirects back to the page."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)
        token = response.context["download_token"]
        self.age_token(token, 40)

        result = self.client.post(
            self.urls(firmware)["ad"],
            {"token": token, "sig": response.context["download_signature"]},
        )

        self.assertRedirects(
            result, self.urls(firmware)["page"], fetch_redirect_response=False
        )
        self.assertTrue(DownloadToken.objects.get().ad_gate_completed)

    def test_ad_gate_rejects_forged_signatures(self):
        """Ad gate rejects forged signatures."""
        firmware = self.make_firmware()
        response = self.open_page(firmware)

        result = self.client.post(
            self.urls(firmware)["ad"],
            {"token": response.context["download_token"], "sig": sign_token("other")},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(result.status_code, 400)


class QuotaTests(DownloadFlowTestCase):
    """Quota tests."""

    @override_settings(FIRMWARE_DOWNLOAD_MAX_PER_DAY=1)
    def test_daily_quota_counts_actual_downloads_for_anonymous_visitors(self):
        """Daily quota counts actual downloads for anonymous visitors."""
        first = self.make_firmware(name="quota-one.zip")
        second = self.make_firmware(name="quota-two.zip")
        for _ in range(3):
            self.open_page(first)
        self.assertEqual(DownloadToken.objects.count(), 1)

        response = self.open_page(first)
        self.age_token(response.context["download_token"], 60)
        self.assertEqual(self.post_start(first, response).status_code, 302)

        blocked = self.client.get(self.urls(second)["page"])

        self.assertRedirects(
            blocked, self.urls(second)["detail"], fetch_redirect_response=False
        )

    @override_settings(FIRMWARE_DOWNLOAD_REQUIRE_LOGIN=True)
    def test_login_requirement_is_enforced_server_side(self):
        """Login requirement is enforced server side."""
        firmware = self.make_firmware()

        anonymous = self.client.get(self.urls(firmware)["page"])

        self.assertRedirects(
            anonymous, self.urls(firmware)["detail"], fetch_redirect_response=False
        )
        self.assertFalse(DownloadToken.objects.exists())


class TokenApiTests(DownloadFlowTestCase):
    """Token API tests."""

    def setUp(self):
        super().setUp()
        user_model = CustomUser
        self.owner = user_model.objects.create_user(
            username="token-owner", email="token-owner@example.test"
        )
        self.stranger = user_model.objects.create_user(
            username="token-stranger", email="token-stranger@example.test"
        )
        self.firmware = self.make_firmware()
        self.token = DownloadToken.objects.create(
            firmware=self.firmware,
            user=self.owner,
            token="owner-secret-token-value",
            expires_at=timezone.now() + timedelta(minutes=30),
        )
        self.api = APIClient()

    def test_tokens_are_read_only_and_never_expose_the_secret(self):
        """Tokens are read only and never expose the secret."""
        self.api.force_authenticate(self.owner)
        url = reverse("firmwares:download-tokens-list")

        listing = self.api.get(url)
        created = self.api.post(
            url,
            {"firmware": str(self.firmware.pk), "ad_gate_required": False},
            format="json",
        )
        detail_url = reverse("firmwares:download-tokens-detail", args=[self.token.pk])
        patched = self.api.patch(detail_url, {"status": "active"}, format="json")
        deleted = self.api.delete(detail_url)

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.json()), 1)
        self.assertNotIn("owner-secret-token-value", listing.content.decode())
        self.assertEqual(listing.json()[0]["firmware_type"], "officialfirmware")
        self.assertEqual(created.status_code, 405)
        self.assertEqual(patched.status_code, 405)
        self.assertEqual(deleted.status_code, 405)
        self.assertEqual(DownloadToken.objects.count(), 1)

    def test_users_only_see_their_own_tokens_and_anonymous_see_none(self):
        """Users only see their own tokens and anonymous see none."""
        url = reverse("firmwares:download-tokens-list")

        self.api.force_authenticate(self.stranger)
        stranger = self.api.get(url)
        self.api.force_authenticate(None)
        anonymous = self.api.get(url)

        self.assertEqual(stranger.json(), [])
        self.assertIn(anonymous.status_code, (401, 403))
