"""Tests for frontend."""

from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.blog.models import Post, PostStatus
from apps.firmwares.models import (
    Brand,
    FirmwarePackageFormat,
    FirmwareSourceType,
    FlashingTool,
    FlashingToolCategory,
    Model,
    OfficialFirmware,
    UnclassifiedFirmware,
)
from apps.firmwares.references import ref_kwargs
from apps.firmwares.tracking_models import FirmwareLinkReport
from apps.users.models import CustomUser


class FirmwareFrontendTests(TestCase):
    """Firmware frontend tests."""

    def setUp(self):
        self.brand = Brand.objects.create(name="Northstar", slug="northstar")
        self.model = Model.objects.create(
            brand=self.brand,
            name="Atlas One",
            slug="atlas-one",
            model_code="NS-A1",
            codename="atlas",
        )

    def create_firmware(self, name: str, *, is_verified: bool) -> OfficialFirmware:
        """Create firmware."""
        return OfficialFirmware.objects.create(
            original_file_name=name,
            stored_file_path=f"/firmware/{name}",
            brand=self.brand,
            model=self.model,
            is_verified=is_verified,
        )

    def create_external_firmware(
        self, name: str = "external-build.zip"
    ) -> OfficialFirmware:
        """Create external firmware."""
        return OfficialFirmware.objects.create(
            original_file_name=name,
            source_type=FirmwareSourceType.EXTERNAL,
            stored_file_path="",
            external_url="https://downloads.example.invalid/firmware.zip",
            brand=self.brand,
            model=self.model,
            file_size=1024,
            is_verified=True,
        )

    def test_homepage_renders_live_catalog_data(self):
        """Homepage renders live catalog data."""
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Northstar")
        self.assertContains(response, "Atlas One")
        self.assertContains(response, "Request a missing model or firmware")
        self.assertNotContains(response, "Find flashing tools")

    def test_homepage_caps_brand_preview_and_keeps_full_directory(self):
        """Homepage caps brand preview and keeps full directory."""
        for index in range(60):
            Brand.objects.create(
                name=f"Brand {index:02}",
                slug=f"brand-{index:02}",
                is_featured=index < 15,
            )

        homepage = self.client.get("/")
        directory = self.client.get(reverse("firmwares:brand_list"))

        self.assertEqual(homepage.status_code, 200)
        self.assertEqual(len(homepage.context["brands"]), 60)
        self.assertEqual(len(homepage.context["featured_brands"]), 12)
        self.assertEqual(homepage.context["search_total"], 61)
        self.assertContains(homepage, "Showing the first 60 of 61 brands.")
        self.assertContains(homepage, reverse("firmwares:brand_list"))
        self.assertEqual(len(directory.context["brands"]), 61)

    def test_universal_search_returns_an_htmx_fragment(self):
        """Universal search returns an HTMX fragment."""
        response = self.client.get(
            reverse("firmwares:universal_search"),
            {"q": "atlas"},
            HTTP_HX_REQUEST="true",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Atlas One")
        self.assertNotContains(response, "<!doctype html>")

    def test_firmware_browse_excludes_unreviewed_records(self):
        """Firmware browse excludes unreviewed records."""
        public_firmware = self.create_firmware("approved-build.zip", is_verified=True)
        self.create_firmware("pending-build.zip", is_verified=False)

        response = self.client.get(reverse("firmwares:browse"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, public_firmware.original_file_name)
        self.assertNotContains(response, "pending-build.zip")

    def test_model_detail_links_to_model_and_brand_articles(self):
        """Model detail links to model and brand articles."""
        response = self.client.get(
            reverse(
                "firmwares:model_detail",
                kwargs={
                    "brand_slug": self.brand.slug,
                    "model_slug": self.model.slug,
                },
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Device guides and articles")
        self.assertContains(
            response,
            reverse(
                "blog:model_posts",
                kwargs={
                    "brand_slug": self.brand.slug,
                    "model_slug": self.model.slug,
                },
            ),
        )
        self.assertContains(
            response,
            reverse("blog:brand_posts", kwargs={"brand_slug": self.brand.slug}),
        )

    def test_firmware_detail_shows_only_live_related_guides(self):
        """Firmware detail shows only live related guides."""
        author = CustomUser.objects.create_user(
            username="firmware-guide-author",
            email="firmware-guide-author@example.com",
            password="firmware-author-test-password",
        )
        firmware = self.create_firmware("guide-linked-build.zip", is_verified=True)
        live_post = Post.objects.create(
            title="Live device setup guide",
            summary="Steps for the supported device.",
            body="<p>Read the verified device setup instructions.</p>",
            author=author,
            firmware_brand=self.brand,
            firmware_model=self.model,
            status=PostStatus.PUBLISHED,
            publish_at=timezone.now(),
        )
        future_post = Post.objects.create(
            title="Future device guide",
            body="<p>This guide is not public yet.</p>",
            author=author,
            firmware_brand=self.brand,
            firmware_model=self.model,
            status=PostStatus.PUBLISHED,
            publish_at=timezone.now() + timedelta(days=1),
        )

        response = self.client.get(
            reverse(
                "firmwares:firmware_detail",
                kwargs={
                    "firmware_type": "official",
                    "firmware_id": str(firmware.pk),
                },
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Guides for this device")
        self.assertContains(response, live_post.title)
        self.assertNotContains(response, future_post.title)

    def test_external_firmware_has_a_report_form_and_badge(self):
        """External firmware has a report form and badge."""
        external = self.create_external_firmware()
        local = self.create_firmware("local-build.zip", is_verified=True)

        external_page = self.client.get(
            reverse(
                "firmwares:firmware_detail",
                kwargs={"firmware_type": "official", "firmware_id": external.pk},
            )
        )
        local_page = self.client.get(
            reverse(
                "firmwares:firmware_detail",
                kwargs={"firmware_type": "official", "firmware_id": local.pk},
            )
        )

        self.assertContains(external_page, "External download")
        self.assertContains(external_page, "Report a broken download link")
        self.assertContains(
            external_page,
            f'action="{reverse("firmwares:firmware_link_report", kwargs={"firmware_type": "official", "firmware_id": external.pk})}"',
            html=False,
        )
        self.assertNotContains(local_page, "Report a broken download link")

    def test_external_link_report_is_csrf_protected_bounded_and_admin_visible(self):
        """External link report is CSRF protected bounded and admin visible."""
        external = self.create_external_firmware("reported-build.zip")
        client = Client(enforce_csrf_checks=True)
        detail_url = reverse(
            "firmwares:firmware_detail",
            kwargs={"firmware_type": "official", "firmware_id": external.pk},
        )
        report_url = reverse(
            "firmwares:firmware_link_report",
            kwargs={"firmware_type": "official", "firmware_id": external.pk},
        )
        client.get(detail_url)
        csrf = client.cookies["csrftoken"].value

        rejected = client.post(report_url, {"reason": "broken"})
        self.assertEqual(rejected.status_code, 403)
        self.assertFalse(FirmwareLinkReport.objects.exists())

        submitted = client.post(
            report_url,
            {
                "reason": FirmwareLinkReport.Reason.REMOVED,
                "details": "The host returns a not found page.",
                "csrfmiddlewaretoken": csrf,
            },
        )
        self.assertEqual(submitted.status_code, 302)
        report = FirmwareLinkReport.objects.get()
        self.assertEqual(report.firmware, external)
        self.assertEqual(report.firmware_name, "reported-build.zip")
        self.assertIsNone(report.reporter)

        superuser = CustomUser.objects.create_superuser(
            username="firmware-link-report-admin",
            email="firmware-link-report-admin@example.com",
            password="firmware-link-admin-test-password",
        )
        client.force_login(superuser)
        admin_page = client.get(
            reverse("admin:firmwares_firmwarelinkreport_changelist")
        )
        self.assertEqual(admin_page.status_code, 200)
        self.assertContains(admin_page, "reported-build.zip")
        details_page = client.get(
            reverse(
                "admin:firmwares_firmwarelinkreport_change",
                args=[report.pk],
            )
        )
        self.assertEqual(details_page.status_code, 200)
        self.assertContains(details_page, "The host returns a not found page.")

    def test_internal_firmware_cannot_receive_an_external_link_report(self):
        """Internal firmware cannot receive an external link report."""
        local = self.create_firmware("local-build.zip", is_verified=True)
        response = self.client.post(
            reverse(
                "firmwares:firmware_link_report",
                kwargs={"firmware_type": "official", "firmware_id": local.pk},
            ),
            {"reason": "broken"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(FirmwareLinkReport.objects.exists())

    def test_external_link_report_rejects_invalid_reason_and_oversized_details(self):
        """External link report rejects invalid reason and oversized details."""
        external = self.create_external_firmware("bounded-report.zip")
        report_url = reverse(
            "firmwares:firmware_link_report",
            kwargs={"firmware_type": "official", "firmware_id": external.pk},
        )

        invalid_reason = self.client.post(
            report_url, {"reason": "not-a-supported-reason"}
        )
        oversized_details = self.client.post(
            report_url,
            {
                "reason": FirmwareLinkReport.Reason.BROKEN,
                "details": "x" * 1001,
            },
        )

        self.assertEqual(invalid_reason.status_code, 302)
        self.assertEqual(oversized_details.status_code, 302)
        self.assertFalse(FirmwareLinkReport.objects.exists())

    def test_a_reporter_cannot_create_duplicate_open_reports(self):
        """A reporter cannot create duplicate open reports."""
        external = self.create_external_firmware("duplicate-report.zip")
        reporter = CustomUser.objects.create_user(
            username="link-report-member",
            email="link-report-member@example.com",
            password="link-report-test-password",
        )
        self.client.force_login(reporter)
        report_url = reverse(
            "firmwares:firmware_link_report",
            kwargs={"firmware_type": "official", "firmware_id": external.pk},
        )
        data = {"reason": FirmwareLinkReport.Reason.BROKEN}

        first = self.client.post(report_url, data)
        second = self.client.post(report_url, data)

        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(
            FirmwareLinkReport.objects.filter(
                reporter=reporter, status=FirmwareLinkReport.Status.OPEN
            ).count(),
            1,
        )

    def test_external_link_report_keeps_its_file_snapshot_after_record_deletion(self):
        """External link report keeps its file snapshot after record deletion."""
        external = self.create_external_firmware("removed-record.zip")
        report = FirmwareLinkReport.objects.create(
            **ref_kwargs(external),
            firmware_name=external.original_file_name,
            reason=FirmwareLinkReport.Reason.REMOVED,
        )

        external.delete()

        report.refresh_from_db()
        self.assertIsNone(report.firmware)
        self.assertEqual(report.firmware_name, "removed-record.zip")

    def test_admin_report_handles_an_unavailable_content_type(self):
        """Keep the firmware-link report list usable after its model is removed."""
        content_type = ContentType.objects.create(
            app_label="retired_catalog", model="retired_firmware"
        )
        FirmwareLinkReport.objects.create(
            content_type=content_type,
            object_id="7dfdf13a-8121-4a2d-bc2c-537669e5907f",
            firmware_name="Archived firmware",
            reason=FirmwareLinkReport.Reason.REMOVED,
        )
        superuser = CustomUser.objects.create_superuser(
            username="retired-link-report-admin",
            email="retired-link-report-admin@example.com",
            password="retired-link-admin-test-password",
        )
        client = Client()
        client.force_login(superuser)

        response = client.get(reverse("admin:firmwares_firmwarelinkreport_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Archived firmware (record removed)")

    def test_unreviewed_firmware_cannot_be_opened_or_downloaded(self):
        """Unreviewed firmware cannot be opened or downloaded."""
        firmware = self.create_firmware("pending-build.zip", is_verified=False)
        params = {
            "firmware_type": "official",
            "firmware_id": str(firmware.pk),
        }

        detail = self.client.get(reverse("firmwares:firmware_detail", kwargs=params))
        download = self.client.get(
            reverse("firmwares:firmware_download", kwargs=params)
        )

        self.assertEqual(detail.status_code, 404)
        self.assertEqual(download.status_code, 404)

    def test_htmx_firmware_filter_uses_fragment_template(self):
        """HTMX firmware filter uses fragment template."""
        response = self.client.get(
            reverse("firmwares:browse"),
            {"brand": self.brand.slug, "q": "approved"},
            HTTP_HX_REQUEST="true",
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<!doctype html>")

    def test_unclassified_firmware_is_publicly_routable_when_verified(self):
        """Unclassified firmware is publicly routable when verified."""
        firmware = UnclassifiedFirmware.objects.create(
            original_file_name="reviewed-unclassified.zip",
            stored_file_path="/firmware/reviewed-unclassified.zip",
            brand=self.brand,
            model=self.model,
            is_verified=True,
        )

        response = self.client.get(
            reverse("firmwares:browse"),
            {"type": "unclassified"},
        )
        detail = self.client.get(
            reverse(
                "firmwares:firmware_detail",
                kwargs={
                    "firmware_type": "unclassified",
                    "firmware_id": str(firmware.pk),
                },
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "reviewed-unclassified.zip")
        self.assertContains(response, "Unclassified")
        self.assertEqual(detail.status_code, 200)

    def test_brand_and_model_counts_include_only_public_unclassified_firmware(self):
        """Brand and model counts include only public unclassified firmware."""
        UnclassifiedFirmware.objects.create(
            original_file_name="reviewed-unclassified.zip",
            stored_file_path="/firmware/reviewed-unclassified.zip",
            brand=self.brand,
            model=self.model,
            is_verified=True,
        )
        UnclassifiedFirmware.objects.create(
            original_file_name="pending-unclassified.zip",
            stored_file_path="/firmware/pending-unclassified.zip",
            brand=self.brand,
            model=self.model,
            is_verified=False,
        )

        brand_list = self.client.get(reverse("firmwares:brand_list"))
        brand_detail = self.client.get(
            reverse("firmwares:brand_detail", kwargs={"slug": self.brand.slug})
        )

        self.assertEqual(brand_list.status_code, 200)
        self.assertEqual(brand_list.context["brands"][0].firmware_count, 1)
        self.assertEqual(brand_detail.status_code, 200)
        self.assertEqual(brand_detail.context["models"][0].firmware_count, 1)

    def test_package_format_filter_is_distinct_from_review_classification(self):
        """Package format filter is distinct from review classification."""
        fastboot = self.create_firmware(
            "xiaomi-fastboot.tgz",
            is_verified=True,
        )
        fastboot.package_format = FirmwarePackageFormat.FASTBOOT_ROM
        fastboot.save(update_fields=["package_format"])
        recovery = self.create_firmware(
            "xiaomi-recovery.zip",
            is_verified=True,
        )
        recovery.package_format = FirmwarePackageFormat.RECOVERY_ROM
        recovery.save(update_fields=["package_format"])

        response = self.client.get(
            reverse("firmwares:browse"),
            {"type": "official", "package_format": "fastboot_rom"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, fastboot.original_file_name)
        self.assertNotContains(response, recovery.original_file_name)
        self.assertContains(response, "Fastboot ROM")
        self.assertContains(response, "Firmware classification")

    def test_flashing_tool_detail_links_to_its_official_url(self):
        """Flashing tool detail links to its official URL."""
        category = FlashingToolCategory.objects.create(
            name="Official utilities",
            slug="official-utilities",
        )
        tool = FlashingTool.objects.create(
            category=category,
            name="Vendor Utility",
            slug="vendor-utility",
            official_url="https://tools.example.test/vendor",
        )

        response = self.client.get(
            reverse("firmwares:flashing_tool_detail", kwargs={"slug": tool.slug})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, tool.official_url)

    def test_staff_can_add_flashing_tool_category_from_admin(self):
        """Staff can add flashing tool category from admin."""
        admin_user = CustomUser.objects.create_user(
            username="tool-category-admin",
            email="tool-category-admin@example.test",
            password="test-password-for-admin",
            is_staff=True,
            is_superuser=True,
        )
        client = Client(enforce_csrf_checks=True)
        client.force_login(admin_user)
        add_url = reverse("admin:firmwares_flashingtoolcategory_add")

        page = client.get(add_url)
        self.assertEqual(page.status_code, 200)
        csrf_token = client.cookies["csrftoken"].value
        response = client.post(
            add_url,
            {
                "csrfmiddlewaretoken": csrf_token,
                "name": "Community Utilities",
                "slug": "community-utilities",
                "description": "Tools maintained by the community.",
                "icon": "wrench",
                "sort_order": "3",
                "is_active": "on",
                "_save": "Save",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            FlashingToolCategory.objects.filter(
                slug="community-utilities",
                name="Community Utilities",
            ).exists()
        )
