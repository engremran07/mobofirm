"""Tests for pages app."""

from __future__ import annotations

from datetime import timedelta
from io import BytesIO

from django.contrib import admin
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile, UploadedFile
from django.db import IntegrityError, models, transaction
from django.test import SimpleTestCase, TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from apps.firmwares.models import OfficialFirmware
from apps.pages import widgets
from apps.pages.models import MAX_PAGE_IMAGE_BYTES, Page
from apps.pages.rendering import plain_text_excerpt, render_page_content
from apps.users.models import CustomUser


class PageRenderingTests(TestCase):
    """Page rendering tests."""

    def test_markdown_is_converted_and_scripts_are_removed(self):
        """Markdown is converted and scripts are removed."""
        html = render_page_content(
            "# Title\n\n<script>alert(1)</script>**bold** [x](javascript:alert(1))",
            "md",
        )

        self.assertIn('<h1 id="section-title">Title</h1>', html)
        self.assertIn("<strong>bold</strong>", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("javascript:", html)

    def test_html_content_is_sanitised_at_render_time(self):
        """HTML content is sanitised at render time."""
        html = render_page_content(
            '<p onclick="steal()">hi</p><iframe src="https://evil.invalid"></iframe>',
            "html",
        )

        self.assertEqual(html, "<p>hi</p>")

    def test_excerpt_is_plain_text_and_truncated(self):
        """Excerpt is plain text and truncated."""
        excerpt = plain_text_excerpt("# Heading\n\n" + "word " * 100, "md", limit=40)

        self.assertLessEqual(len(excerpt), 40)
        self.assertNotIn("<", excerpt)


class PageImageValidationTests(SimpleTestCase):
    """Page image validation tests."""

    def test_open_graph_image_uploads_are_bounded(self):
        """Open graph image uploads are bounded."""
        accepted = SimpleUploadedFile(
            "page.png", b"x" * MAX_PAGE_IMAGE_BYTES, content_type="image/png"
        )
        rejected = SimpleUploadedFile(
            "page.png",
            b"x" * (MAX_PAGE_IMAGE_BYTES + 1),
            content_type="image/png",
        )
        unknown_size = UploadedFile(BytesIO(b"x"), "page.png", "image/png", size=None)
        field = Page._meta.get_field("og_image")
        assert isinstance(field, models.Field)

        field.run_validators(accepted)
        with self.assertRaises(ValidationError):
            field.run_validators(rejected)
        with self.assertRaises(ValidationError):
            field.run_validators(unknown_size)


class PageVisibilityTests(TestCase):
    """Page visibility tests."""

    def setUp(self):
        user_model = CustomUser
        self.member = user_model.objects.create_user(
            username="page_member",
            email="page-member@example.com",
            password="Pass-12345!",
        )
        self.staff = user_model.objects.create_user(
            username="page_staff",
            email="page-staff@example.com",
            password="Pass-12345!",
            is_staff=True,
        )
        self.public = Page.objects.create(
            slug="about", title="About", content="Hello **world**", status="published"
        )

    def test_published_page_renders_markdown(self):
        """Published page renders markdown."""
        response = self.client.get(reverse("pages:page", kwargs={"slug": "about"}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<strong>world</strong>", html=True)

    def test_draft_scheduled_and_expired_pages_are_not_found(self):
        """Draft scheduled and expired pages are not found."""
        now = timezone.now()
        Page.objects.create(slug="draft", title="Draft", content="x")
        Page.objects.create(
            slug="later",
            title="Later",
            content="x",
            status="published",
            publish_at=now + timedelta(days=1),
        )
        Page.objects.create(
            slug="gone",
            title="Gone",
            content="x",
            status="published",
            unpublish_at=now - timedelta(minutes=1),
        )

        for slug in ("draft", "later", "gone", "missing"):
            with self.subTest(slug=slug):
                response = self.client.get(reverse("pages:page", kwargs={"slug": slug}))
                self.assertEqual(response.status_code, 404)

    def test_access_levels_hide_pages_without_leaking_existence(self):
        """Access levels hide pages without leaking existence."""
        Page.objects.create(
            slug="members",
            title="Members",
            content="x",
            status="published",
            access_level="auth",
        )
        Page.objects.create(
            slug="internal",
            title="Internal",
            content="x",
            status="published",
            access_level="staff",
        )
        url_members = reverse("pages:page", kwargs={"slug": "members"})
        url_internal = reverse("pages:page", kwargs={"slug": "internal"})

        self.assertEqual(self.client.get(url_members).status_code, 404)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(url_members).status_code, 200)
        self.assertEqual(self.client.get(url_internal).status_code, 404)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url_internal).status_code, 200)

    def test_index_lists_only_visible_pages(self):
        """Index lists only visible pages."""
        Page.objects.create(slug="hidden", title="Hidden page", content="x")

        response = self.client.get(reverse("pages:index"))

        self.assertContains(response, "About")
        self.assertNotContains(response, "Hidden page")

    def test_cms_pages_live_under_help_prefix_and_legacy_urls_redirect(self):
        """Cms pages live under help prefix and legacy URLs redirect."""
        self.assertEqual(self.public.get_absolute_url(), "/help/about/")
        self.assertEqual(self.client.get("/pages/").status_code, 301)
        self.assertEqual(self.client.get("/pages/")["Location"], "/help/")
        self.assertEqual(
            self.client.get("/pages/about/?from=legacy")["Location"],
            "/help/about/?from=legacy",
        )
        with self.assertRaises(NoReverseMatch):
            reverse("pages:home_landing")

    def test_unpublish_must_follow_publish(self):
        """Unpublish must follow publish."""
        now = timezone.now()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Page.objects.create(
                slug="bad-window",
                title="Bad",
                content="x",
                publish_at=now,
                unpublish_at=now - timedelta(days=1),
            )

    def test_admin_registration(self):
        """Admin registration."""
        self.assertIn(Page, admin.site._registry)


class PageWidgetTests(TestCase):
    """Page widget tests."""

    def setUp(self):
        cache.clear()
        self.uploader = CustomUser.objects.create_user(
            username="widget_uploader",
            email="widget-uploader@example.com",
            password="Pass-12345!",
        )

    def _firmware(self, name: str, **flags) -> OfficialFirmware:
        return OfficialFirmware.objects.create(
            original_file_name=name,
            stored_file_path=f"/firmware/{name}",
            uploader=self.uploader,
            **flags,
        )

    def test_latest_firmware_widget_only_lists_active_reviewed_files(self):
        """Latest firmware widget only lists active reviewed files."""
        self._firmware("public.zip", is_verified=True, is_active=True)
        self._firmware("unreviewed.zip", is_verified=False, is_active=True)
        self._firmware("inactive.zip", is_verified=True, is_active=False)

        names = [item["file_name"] for item in widgets.latest_firmwares(limit=10)]

        self.assertEqual(names, ["public.zip"])

    def test_widget_cache_is_invalidated_when_firmware_changes(self):
        """Widget cache is invalidated when firmware changes."""
        firmware = self._firmware("first.zip", is_verified=True)
        self.assertEqual(len(widgets.latest_firmwares(limit=10)), 1)

        firmware.is_verified = False
        firmware.save()

        self.assertEqual(widgets.latest_firmwares(limit=10), [])
