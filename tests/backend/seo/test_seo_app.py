"""Tests for SEO app."""

from __future__ import annotations

import uuid
from xml.etree import ElementTree

from django.contrib import admin
from django.contrib.contenttypes.models import ContentType
from django.contrib.sitemaps import Sitemap
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.blog.models import Post, PostStatus
from apps.core.models import AppRegistry
from apps.core.utils import feature_flags
from apps.firmwares.models import Brand, Model, OfficialFirmware
from apps.pages.models import Page
from apps.seo import models as seo_models
from apps.seo import sitemap_registry
from apps.seo.models import (
    LinkableEntity,
    Metadata,
    Redirect,
    SEOModel,
    SEOSettings,
)
from apps.seo.policy import route_ref
from apps.users.models import CustomUser

SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


class SeoSettingsAuthorityTests(TestCase):
    """SEO settings authority tests."""

    def test_database_settings_are_the_only_authority_for_feature_flags(self):
        """Database settings are the only authority for feature flags."""
        self.assertTrue(feature_flags.seo_enabled())

        row = SEOSettings.get_solo()
        row.seo_enabled = False
        row.save()

        self.assertFalse(feature_flags.seo_enabled())
        self.assertFalse(hasattr(seo_models, "SeoAutomationSettings"))

    def test_app_registry_flag_disables_the_seo_api(self):
        """App registry flag disables the SEO API."""
        registry = AppRegistry.get_solo()
        registry.seo_enabled = False
        registry.save()

        self.assertFalse(feature_flags.seo_enabled())

    def test_object_ids_accept_uuid_primary_keys(self):
        """Object IDs accept UUID primary keys."""
        content_type = ContentType.objects.get_for_model(Page)
        seo = SEOModel.objects.create(
            content_type=content_type, object_id=str(uuid.uuid4())
        )

        self.assertEqual(len(seo.object_id), 36)


class SitemapRegistryTests(TestCase):
    """Sitemap registry tests."""

    def setUp(self):
        self.author = CustomUser.objects.create_user(
            username="seo_author",
            email="seo-author@example.com",
            password="Pass-12345!",
        )
        Post.objects.create(
            title="Indexed post",
            body="<p>Body</p>",
            author=self.author,
            status=PostStatus.PUBLISHED,
            publish_at=timezone.now(),
        )
        Page.objects.create(
            slug="about", title="About", content="x", status="published"
        )

    def test_default_registry_wires_every_installed_content_app(self):
        """Default registry wires every installed content app."""
        sections = sitemap_registry.get_sitemaps()

        self.assertEqual(
            set(sections),
            {
                "static",
                "pages",
                "blog",
                "brands",
                "chipsets",
                "chipset-vendors",
                "models",
                "firmware",
                "tools",
                "drivers",
                "tool-categories",
                "tags",
            },
        )

    def test_runtime_registration_validates_and_can_be_removed(self):
        """Runtime registration validates and can be removed."""

        class Extra(Sitemap):
            """Extra used by these tests."""

            def items(self):
                return ["/extra/"]

            def location(self, item):
                return item

        sitemap_registry.register_sitemap("extra", Extra)
        self.addCleanup(sitemap_registry.unregister_sitemap, "extra")
        self.assertIn("extra", sitemap_registry.get_sitemaps())
        with self.assertRaises(ValueError):
            sitemap_registry.register_sitemap("bad/name", Extra)

    def test_sitemap_index_lists_non_empty_sections_with_absolute_urls(self):
        """Sitemap index lists non empty sections with absolute URLs."""
        response = self.client.get("/sitemap.xml")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/xml; charset=utf-8")
        locations = [
            node.text
            for node in ElementTree.fromstring(response.content).findall(
                "sm:sitemap/sm:loc", SITEMAP_NS
            )
        ]
        self.assertIn("http://testserver/sitemap-blog-1.xml", locations)
        self.assertIn("http://testserver/sitemap-pages-1.xml", locations)
        self.assertNotIn("http://testserver/sitemap-firmware-1.xml", locations)

    def test_human_sitemap_is_live_categorized_and_excludes_private_routes(self):
        """Human sitemap is live categorized and excludes private routes."""
        brand = Brand.objects.create(name="Sitemap Brand", slug="sitemap-brand")
        model = Model.objects.create(
            brand=brand,
            name="Sitemap Phone",
            slug="sitemap-phone",
            is_active=True,
        )
        OfficialFirmware.objects.create(
            original_file_name="sitemap-firmware.zip",
            stored_file_path="/firmware/sitemap-firmware.zip",
            brand=brand,
            model=model,
            is_verified=True,
        )

        response = self.client.get(reverse("seo_public:human_sitemap"))

        self.assertEqual(response.status_code, 200)
        paths = {
            link["url"]
            for section in response.context["sections"]
            for link in section["links"]
        }
        self.assertContains(response, "Explore")
        self.assertContains(response, "Devices and firmware")
        self.assertContains(response, "Blog and community")
        self.assertContains(response, "About")
        self.assertContains(response, "Indexed post")
        self.assertContains(response, "Sitemap Brand")
        self.assertContains(response, "Sitemap Phone")
        self.assertIn("/", paths)
        self.assertContains(response, "/site-map/")
        self.assertNotContains(response, "/admin/")
        self.assertNotContains(response, "/accounts/login/")
        self.assertEqual(
            self.client.head(reverse("seo_public:human_sitemap")).status_code,
            200,
        )

    def test_human_sitemap_applies_bulk_loaded_route_overrides(self):
        """Human sitemap applies bulk loaded route overrides."""
        content_type = ContentType.objects.get_for_model(SEOSettings)
        _, object_id = route_ref("/")
        seo = SEOModel.objects.create(
            content_type=content_type,
            object_id=object_id,
        )
        Metadata.objects.create(seo=seo, noindex=True)

        response = self.client.get(reverse("seo_public:human_sitemap"))
        paths = {
            link["url"]
            for section in response.context["sections"]
            for link in section["links"]
        }

        self.assertNotIn("/", paths)
        static_sitemap = self.client.get("/sitemap-static-1.xml")
        self.assertEqual(static_sitemap.status_code, 200)
        self.assertNotIn(b"<loc>http://testserver/</loc>", static_sitemap.content)

    def test_human_sitemap_does_not_read_settings_per_route(self):
        """Human sitemap does not read settings per route."""
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(reverse("seo_public:human_sitemap"))

        self.assertEqual(response.status_code, 200)
        settings_reads = [
            query
            for query in captured.captured_queries
            if "seo_seosettings" in query["sql"].lower()
            and query["sql"].lstrip().lower().startswith("select")
        ]
        self.assertLessEqual(len(settings_reads), 3)
        metadata_reads = [
            query
            for query in captured.captured_queries
            if "seo_metadata" in query["sql"].lower()
            and query["sql"].lstrip().lower().startswith("select")
        ]
        self.assertLessEqual(len(metadata_reads), 3)
        self.assertLessEqual(len(captured.captured_queries), 100)

    def test_section_sitemap_contains_published_content_only(self):
        """Section sitemap contains published content only."""
        Page.objects.create(slug="draft-page", title="Draft", content="x")

        pages = self.client.get("/sitemap-pages-1.xml")
        blog = self.client.get("/sitemap-blog-1.xml")

        self.assertContains(pages, "/help/about/")
        self.assertNotContains(pages, "draft-page")
        self.assertContains(blog, "/blog/indexed-post/")

    def test_unknown_section_and_bad_page_are_404(self):
        """Unknown section and bad page are 404."""
        self.assertEqual(self.client.get("/sitemap-nope.xml").status_code, 404)
        self.assertEqual(self.client.get("/sitemap-nope-1.xml").status_code, 404)
        self.assertEqual(self.client.get("/sitemap-blog-99.xml").status_code, 404)
        self.assertEqual(self.client.get("/sitemap-blog-0.xml").status_code, 404)
        self.assertEqual(
            self.client.get("/sitemap-blog.xml", {"p": "99"}, follow=True).status_code,
            404,
        )
        self.assertEqual(self.client.get("/sitemap-blog.xml?p=abc").status_code, 404)

    @override_settings(SITE_URL="https://example.org")
    def test_site_url_setting_controls_the_origin(self):
        """Site URL setting controls the origin."""
        response = self.client.get("/sitemap.xml")

        self.assertContains(response, "https://example.org/sitemap-blog-1.xml")

    def test_sitemap_is_disabled_by_seo_settings(self):
        """Sitemap is disabled by SEO settings."""
        row = SEOSettings.get_solo()
        row.sitemap_enabled = False
        row.save()

        self.assertEqual(self.client.get("/sitemap.xml").status_code, 404)
        self.assertNotContains(self.client.get("/robots.txt"), "Sitemap:")

    def test_footer_links_to_xml_sitemap_only_when_sitemap_is_enabled(self):
        """Footer links to XML sitemap only when sitemap is enabled."""
        response = self.client.get("/")
        self.assertContains(
            response,
            f'<a href="{reverse("seo_public:sitemap")}">XML sitemap</a>',
            html=True,
        )

        row = SEOSettings.get_solo()
        row.sitemap_enabled = False
        row.save()
        self.assertNotContains(self.client.get("/"), "XML sitemap")

    def test_robots_txt_points_to_the_sitemap_and_blocks_private_areas(self):
        """Robots txt points to the sitemap and blocks private areas."""
        response = self.client.get("/robots.txt")

        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        body = response.content.decode()
        self.assertIn("Disallow: /admin/", body)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", body)


class RedirectTests(TestCase):
    """Redirect tests."""

    def test_active_redirect_serves_instead_of_404(self):
        """Active redirect serves instead of 404."""
        Redirect.objects.create(source="/old/", target="/new/", is_permanent=True)

        response = self.client.get("/old/")

        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "/new/")

    def test_inactive_or_unknown_redirects_stay_404_and_real_pages_win(self):
        """Inactive or unknown redirects stay 404 and real pages win."""
        Redirect.objects.create(source="/off/", target="/new/", is_active=False)
        Redirect.objects.create(source="/health/live/", target="/elsewhere/")

        self.assertEqual(self.client.get("/off/").status_code, 404)
        self.assertEqual(self.client.get("/health/live/").status_code, 200)

    def test_redirect_validation_rejects_unsafe_targets(self):
        """Redirect validation rejects unsafe targets."""
        for source, target in (
            ("/a/", "javascript:alert(1)"),
            ("/a/", "//evil.invalid/x"),
            ("a/", "/b/"),
            ("/a/", "/a/"),
        ):
            with (
                self.subTest(source=source, target=target),
                self.assertRaises(ValidationError),
            ):
                Redirect(source=source, target=target).full_clean()

        Redirect(source="/ok/", target="https://example.org/x").full_clean()


class SeoIntegrationTests(TestCase):
    """SEO integration tests."""

    def test_saving_a_post_registers_a_linkable_entity(self):
        """Saving a post registers a linkable entity."""
        author = CustomUser.objects.create_user(
            username="linker", email="linker@example.com", password="Pass-12345!"
        )

        post = Post.objects.create(
            title="Linkable post", body="<p>x</p>", author=author, summary="alpha,beta"
        )

        entity = LinkableEntity.objects.get(object_id=str(post.pk))
        self.assertEqual(entity.title, "Linkable post")
        self.assertEqual(entity.url, post.get_absolute_url())

    def test_dashboard_requires_staff(self):
        """Dashboard requires staff."""
        url = reverse("seo:dashboard")
        self.assertEqual(self.client.get(url).status_code, 302)

        staff = CustomUser.objects.create_user(
            username="seo_staff",
            email="seo-staff@example.com",
            password="Pass-12345!",
            is_staff=True,
        )
        self.client.force_login(staff)
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sitemap sections")

    def test_all_models_are_registered_in_the_admin(self):
        """All models are registered in the admin."""
        for model in (SEOSettings, Redirect, LinkableEntity, SEOModel):
            with self.subTest(model=model.__name__):
                self.assertTrue(admin.site.is_registered(model))
