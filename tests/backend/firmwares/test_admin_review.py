"""Tests for admin review."""

from __future__ import annotations

import tempfile
import warnings
from pathlib import Path

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.paginator import UnorderedObjectListWarning
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.firmwares.chipsets import create_chipset_record
from apps.firmwares.models import (
    AdGateLog,
    Brand,
    DownloadSession,
    DownloadToken,
    Model,
    OfficialFirmware,
    PendingFirmware,
)
from apps.firmwares.services import handle_upload
from apps.firmwares.tracking_models import FirmwareLinkReport
from apps.users.models import CustomUser
from tests.backend.html_helpers import payload


class FirmwareAdminTests(TestCase):
    """Firmware admin tests."""

    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        override = override_settings(FIRMWARE_STORAGE_ROOT=Path(storage.name))
        override.enable()
        self.addCleanup(override.disable)
        user_model = CustomUser
        self.admin_user = user_model.objects.create_superuser(
            username="admin-reviewer", email="admin-reviewer@example.test"
        )
        self.uploader = user_model.objects.create_user(
            username="admin-uploader", email="admin-uploader@example.test"
        )
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.pending = handle_upload(
            uploader=self.uploader,
            uploaded_brand=None,
            uploaded_model=None,
            uploaded_variant=None,
            file_obj=SimpleUploadedFile("admin.zip", b"admin-bytes"),
            is_password_protected=False,
            password=None,
        )
        self.changelist = reverse("admin:firmwares_pendingfirmware_changelist")

    def run_action(self, action, **extra):
        """Run action."""
        data = {
            "action": action,
            "_selected_action": [str(self.pending.pk)],
            "index": "0",
        }
        data.update(extra)
        return self.client.post(self.changelist, data, follow=True)

    def test_approving_requires_an_explicit_category(self):
        """Approving requires an explicit category."""
        response = self.run_action("approve_selected", category="", notes="ok")

        self.assertContains(response, "Choose a firmware category")
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.admin_decision, "pending")
        self.assertFalse(OfficialFirmware.objects.exists())

    def test_a_missing_size_is_editable_and_a_verified_size_stays_locked(self):
        """A missing size is editable and a verified size stays locked."""
        change = reverse(
            "admin:firmwares_pendingfirmware_change", args=[self.pending.pk]
        )
        self.assertNotContains(self.client.get(change), 'name="file_size"')

        PendingFirmware.objects.filter(pk=self.pending.pk).update(file_size=None)
        page = self.client.get(change)
        self.assertContains(page, 'name="file_size"')

        untouched = self.client.post(change, payload(page, "pendingfirmware_form"))
        self.assertEqual(untouched.status_code, 200)
        self.assertIn("file_size", untouched.context["adminform"].form.errors)

        fixed = self.client.post(
            change, payload(page, "pendingfirmware_form", file_size="1024")
        )
        self.assertEqual(fixed.status_code, 302)
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.file_size, 1024)

    def test_approve_action_routes_the_upload_and_records_the_reviewer(self):
        """Approve action routes the upload and records the reviewer."""
        self.run_action("approve_selected", category="official", notes="Looks right")

        self.pending.refresh_from_db()
        record = OfficialFirmware.objects.get()
        self.assertEqual(self.pending.admin_decision, "approved")
        self.assertEqual(self.pending.reviewed_by, self.admin_user)
        self.assertEqual(self.pending.admin_notes, "Looks right")
        self.assertTrue(record.is_verified)
        self.assertEqual(record.reviewed_by, self.admin_user)

    def test_reject_action_needs_a_reason(self):
        """Reject action needs a reason."""
        missing = self.run_action("reject_selected", notes="")
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.admin_decision, "pending")
        self.assertContains(missing, "A reason is required")

        self.run_action("reject_selected", notes="Duplicate upload")

        self.pending.refresh_from_db()
        self.assertEqual(self.pending.admin_decision, "rejected")
        self.assertEqual(self.pending.admin_notes, "Duplicate upload")

    def test_withdraw_action_returns_an_approved_upload_to_pending(self):
        """Withdraw action returns an approved upload to pending."""
        self.run_action("approve_selected", category="official")

        self.run_action("withdraw_selected", notes="Bad build")

        self.pending.refresh_from_db()
        self.assertEqual(self.pending.admin_decision, "pending")
        self.assertFalse(OfficialFirmware.objects.exists())

    def test_staff_without_the_change_permission_cannot_review(self):
        """Staff without the change permission cannot review."""
        reviewer_less = CustomUser.objects.create_user(
            username="view-only", email="view-only@example.test", is_staff=True
        )
        from django.contrib.auth.models import Permission

        reviewer_less.user_permissions.add(
            Permission.objects.get(codename="view_pendingfirmware")
        )
        client = Client()
        client.force_login(reviewer_less)

        response = client.post(
            self.changelist,
            {
                "action": "approve_selected",
                "_selected_action": [str(self.pending.pk)],
                "category": "official",
                "index": "0",
            },
            follow=True,
        )

        self.pending.refresh_from_db()
        self.assertEqual(self.pending.admin_decision, "pending")
        self.assertEqual(response.status_code, 200)

    def test_pending_firmware_cannot_be_added_by_hand(self):
        """Pending firmware cannot be added by hand."""
        response = self.client.get(reverse("admin:firmwares_pendingfirmware_add"))

        self.assertEqual(response.status_code, 403)

    def test_typed_firmware_cannot_be_added_and_review_fields_are_read_only(self):
        """Typed firmware cannot be added and review fields are read only."""
        brand = Brand.objects.create(name="Admin Brand", slug="admin-brand")
        model = Model.objects.create(
            brand=brand, name="Admin Phone", slug="admin-phone"
        )
        firmware = OfficialFirmware.objects.create(
            original_file_name="admin-record.zip",
            stored_file_path="/f/admin-record.zip",
            file_size=1024,
            brand=brand,
            model=model,
        )

        add = self.client.get(reverse("admin:firmwares_officialfirmware_add"))
        change = self.client.get(
            reverse("admin:firmwares_officialfirmware_change", args=[firmware.pk])
        )
        self.assertContains(change, 'name="file_size"')
        forged = self.client.post(
            reverse("admin:firmwares_officialfirmware_change", args=[firmware.pk]),
            {
                "original_file_name": "admin-record.zip",
                "is_verified": "on",
                "stored_file_path": "https://evil.example.test/x.zip",
                "is_active": "on",
                "package_format": "unknown",
                "brand": brand.pk,
                "model": model.pk,
                "partitions": "[]",
                "metadata": "{}",
            },
        )

        self.assertEqual(add.status_code, 403)
        self.assertEqual(change.status_code, 200)
        self.assertNotContains(change, 'name="is_verified"')
        self.assertNotContains(change, 'name="stored_file_path"')
        firmware.refresh_from_db()
        self.assertFalse(firmware.is_verified)
        self.assertEqual(firmware.stored_file_path, "/f/admin-record.zip")
        self.assertIn(forged.status_code, (200, 302))

    def test_deactivating_firmware_from_the_admin_hides_it(self):
        """Deactivating firmware from the admin hides it."""
        brand = Brand.objects.create(name="Toggle Brand", slug="toggle-brand")
        firmware = OfficialFirmware.objects.create(
            original_file_name="toggle.zip",
            stored_file_path="/f/toggle.zip",
            file_size=1024,
            brand=brand,
            is_verified=True,
        )

        self.client.post(
            reverse("admin:firmwares_officialfirmware_changelist"),
            {
                "action": "deactivate_selected",
                "_selected_action": [str(firmware.pk)],
                "index": "0",
            },
        )

        firmware.refresh_from_db()
        self.assertFalse(firmware.is_active)

    def test_new_admin_pages_render(self):
        """New admin pages render."""
        chipset = create_chipset_record(
            vendor="MediaTek", name="Helio G99", slug="mediatek-helio-g99"
        )
        brand = Brand.objects.create(name="Page Brand", slug="page-brand")
        firmware = OfficialFirmware.objects.create(
            original_file_name="page.zip",
            stored_file_path="/f/page.zip",
            file_size=1024,
            brand=brand,
        )
        token = DownloadToken.objects.create(
            firmware=firmware, token="admin-token", expires_at=firmware.created_at
        )
        session = DownloadSession.objects.create(token=token)
        AdGateLog.objects.create(token=token, session=session)

        urls = [
            reverse("admin:firmwares_chipset_changelist"),
            reverse("admin:firmwares_chipset_change", args=[chipset.pk]),
            reverse("admin:firmwares_automatedbloglink_changelist"),
            reverse("admin:firmwares_downloadtoken_changelist"),
            reverse("admin:firmwares_downloadtoken_change", args=[token.pk]),
            reverse("admin:firmwares_downloadsession_changelist"),
            reverse("admin:firmwares_adgatelog_changelist"),
            reverse("admin:firmwares_pendingfirmware_change", args=[self.pending.pk]),
            reverse("admin:firmwares_flashingtool_add"),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertFalse(
            PendingFirmware.objects.filter(admin_decision="approved").exists()
        )

    def test_download_token_changelist_handles_a_retired_firmware_content_type(self):
        """Download token changelist handles a retired firmware content type."""
        retired_type, _created = ContentType.objects.get_or_create(
            app_label="retired_firmware_app", model="deleted_firmware"
        )
        DownloadToken.objects.create(
            content_type=retired_type,
            object_id="00000000-0000-0000-0000-000000000001",
            expires_at=self.pending.created_at,
        )

        response = self.client.get(reverse("admin:firmwares_downloadtoken_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "-")

    def test_firmware_link_report_changelist_prefetches_firmware_targets(self):
        """Firmware link report changelist prefetches firmware targets."""
        brand = Brand.objects.create(name="Report Brand", slug="report-brand")
        content_type = ContentType.objects.get_for_model(OfficialFirmware)
        firmware_rows = [
            OfficialFirmware.objects.create(
                original_file_name=f"report-{index}.zip",
                stored_file_path=f"/f/report-{index}.zip",
                file_size=1024,
                brand=brand,
            )
            for index in range(2)
        ]
        for firmware in firmware_rows:
            FirmwareLinkReport.objects.create(
                content_type=content_type,
                object_id=firmware.pk,
                firmware_name=firmware.original_file_name,
                reason=FirmwareLinkReport.Reason.BROKEN,
            )

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                reverse("admin:firmwares_firmwarelinkreport_changelist")
            )

        self.assertEqual(response.status_code, 200)
        firmware_queries = [
            query
            for query in queries
            if OfficialFirmware._meta.db_table in query["sql"]
        ]
        self.assertEqual(len(firmware_queries), 1)

    def test_firmware_link_report_changelist_handles_a_retired_content_type(self):
        """Firmware link report changelist handles a retired content type."""
        retired_type, _created = ContentType.objects.get_or_create(
            app_label="retired_firmware_app", model="deleted_firmware"
        )
        FirmwareLinkReport.objects.create(
            content_type=retired_type,
            object_id="00000000-0000-0000-0000-000000000001",
            firmware_name="Archived firmware",
            reason=FirmwareLinkReport.Reason.REMOVED,
        )

        response = self.client.get(
            reverse("admin:firmwares_firmwarelinkreport_changelist")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Archived firmware (record removed)")

    def test_chipset_changelist_is_stably_ordered(self):
        """Avoid nondeterministic pagination after annotating chipset counts."""
        create_chipset_record(
            vendor="MediaTek", name="Helio G99", slug="mediatek-helio-g99"
        )

        with warnings.catch_warnings():
            warnings.simplefilter("error", UnorderedObjectListWarning)
            response = self.client.get(reverse("admin:firmwares_chipset_changelist"))

        self.assertEqual(response.status_code, 200)
