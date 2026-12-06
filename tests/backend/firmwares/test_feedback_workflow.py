"""Tests for feedback workflow."""

from __future__ import annotations

from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.firmwares.models import (
    Brand,
    DeviceDriver,
    EngineeringFirmware,
    FirmwareSourceType,
    Model,
    VerificationCredit,
    VerificationReport,
)
from apps.firmwares.services import (
    FirmwareUploadError,
    decide_verification_report,
    submit_verification_report,
)
from apps.gamification.constants import FIRMWARE_TEST_REVIEWED
from apps.gamification.models import XPRule, XPTransaction
from apps.users.models import CustomUser
from apps.wallet.models import LedgerEntry, RewardRule


class FirmwareFeedbackWorkflowTests(TestCase):
    """Firmware feedback workflow tests."""

    def setUp(self):
        user_model = CustomUser
        self.member = user_model.objects.create_user(
            username="feedback-member",
            email="feedback-member@example.test",
            email_verified_at=timezone.now(),
        )
        self.unverified_member = user_model.objects.create_user(
            username="unverified-feedback-member",
            email="unverified-feedback-member@example.test",
        )
        self.brand = Brand.objects.create(name="Northstar", slug="northstar")
        self.model = Model.objects.create(
            brand=self.brand, name="Atlas One", slug="atlas-one"
        )
        self.firmware = EngineeringFirmware.objects.create(
            original_file_name="atlas-readback.zip",
            source_type=FirmwareSourceType.STORED,
            stored_file_path="firmwares/atlas-readback.zip",
            brand=self.brand,
            model=self.model,
            is_verified=True,
        )
        self.feedback_url = reverse(
            "firmwares:firmware_test_feedback",
            kwargs={
                "firmware_type": "engineering",
                "firmware_id": self.firmware.pk,
            },
        )
        self.detail_url = reverse(
            "firmwares:firmware_detail",
            kwargs={
                "firmware_type": "engineering",
                "firmware_id": self.firmware.pk,
            },
        )

    def _submit_report(self, *, verdict=VerificationReport.Verdict.PASS):
        return submit_verification_report(
            firmware=self.firmware,
            contributor=self.member,
            verdict=verdict,
            method=VerificationReport.TestMethod.READBACK,
            details="Read-back booted and reached the home screen.",
        )

    def _reviewer(self):
        reviewer = CustomUser.objects.create_user(
            username="feedback-reviewer",
            email="feedback-reviewer@example.test",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="firmwares",
            codename="change_verificationreport",
        )
        reviewer.user_permissions.add(permission)
        return reviewer

    def test_feedback_requires_verified_email_and_valid_csrf(self):
        """Feedback requires verified email and valid CSRF."""
        unverified_client = Client()
        unverified_client.force_login(self.unverified_member)
        denied = unverified_client.post(
            self.feedback_url,
            {
                "verdict": VerificationReport.Verdict.PASS,
                "method": VerificationReport.TestMethod.READBACK,
                "details": "Read-back booted and reached the home screen.",
            },
        )
        self.assertEqual(denied.status_code, 302)
        self.assertFalse(VerificationReport.objects.exists())

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.member)
        client.get(self.feedback_url)
        csrf_token = client.cookies["csrftoken"].value
        payload = {
            "verdict": VerificationReport.Verdict.PASS,
            "method": VerificationReport.TestMethod.READBACK,
            "details": "Read-back booted and reached the home screen.",
        }

        rejected = client.post(self.feedback_url, payload)
        self.assertEqual(rejected.status_code, 403)
        self.assertFalse(VerificationReport.objects.exists())

        submitted = client.post(
            self.feedback_url,
            {**payload, "csrfmiddlewaretoken": csrf_token},
        )
        self.assertRedirects(submitted, self.detail_url)
        report = VerificationReport.objects.get()
        self.assertIsNone(report.firmware)
        self.assertEqual(report.firmware_target, self.firmware)
        self.assertEqual(report.contributor, self.member)
        self.assertEqual(report.status, VerificationReport.Status.SUBMITTED)

        duplicate = client.post(
            self.feedback_url,
            {**payload, "csrfmiddlewaretoken": csrf_token},
        )
        self.assertEqual(duplicate.status_code, 200)
        self.assertContains(duplicate, "awaiting review")
        self.assertEqual(VerificationReport.objects.count(), 1)

    def test_invalid_firmware_or_feedback_cannot_create_a_report(self):
        """Invalid firmware or feedback cannot create a report."""
        with self.assertRaises(FirmwareUploadError):
            submit_verification_report(
                firmware=self.firmware,
                contributor=self.member,
                verdict=VerificationReport.Verdict.PASS,
                method=VerificationReport.TestMethod.READBACK,
                details="short",
            )

        self.firmware.is_verified = False
        self.firmware.save(update_fields=["is_verified"])
        with self.assertRaises(FirmwareUploadError):
            self._submit_report()
        self.assertFalse(VerificationReport.objects.exists())

    def test_removing_firmware_content_type_cascades_generic_feedback_records(self):
        """Removing firmware content type cascades generic feedback records."""
        report = self._submit_report()
        content_type = ContentType.objects.get_for_model(
            self.firmware, for_concrete_model=False
        )
        self.assertEqual(report.content_type_id, content_type.pk)
        credit = VerificationCredit.objects.create(
            user=self.member,
            content_type=content_type,
            object_id=self.firmware.pk,
            credits_earned=10,
        )

        content_type.delete()

        self.assertFalse(VerificationReport.objects.filter(pk=report.pk).exists())
        self.assertFalse(VerificationCredit.objects.filter(pk=credit.pk).exists())

    def test_only_staff_with_permission_can_review_and_publish_rewards_once(self):
        """Only staff with permission can review and publish rewards once."""
        report = self._submit_report()
        unprivileged = CustomUser.objects.create_user(
            username="unprivileged-reviewer",
            email="unprivileged-reviewer@example.test",
            is_staff=True,
        )
        with self.assertRaises(PermissionDenied):
            decide_verification_report(
                report.pk,
                unprivileged,
                decision=VerificationReport.Status.PUBLISHED,
            )

        reviewer = self._reviewer()
        RewardRule.objects.update_or_create(
            event_key="firmware.test_feedback_approved",
            defaults={
                "label": "Firmware test feedback approved",
                "app": "firmwares",
                "enabled": True,
                "credits": 10,
                "requires_verified_email": True,
                "per_object_once": True,
            },
        )
        XPRule.objects.update_or_create(
            event_key=FIRMWARE_TEST_REVIEWED,
            defaults={"label": "Firmware test feedback approved", "xp": 10},
        )

        with self.captureOnCommitCallbacks(execute=True):
            reviewed = decide_verification_report(
                report.pk,
                reviewer,
                decision=VerificationReport.Status.PUBLISHED,
            )

        self.assertEqual(reviewed.status, VerificationReport.Status.PUBLISHED)
        self.assertEqual(reviewed.reviewed_by, reviewer)
        self.assertTrue(
            VerificationCredit.objects.filter(
                user=self.member,
                content_type=ContentType.objects.get_for_model(
                    self.firmware, for_concrete_model=False
                ),
                object_id=self.firmware.pk,
                report=report,
                credits_earned=10,
            ).exists()
        )
        self.assertEqual(
            LedgerEntry.objects.filter(
                wallet__user=self.member,
                key__startswith="firmware.test_feedback:",
            ).count(),
            1,
        )
        self.assertEqual(
            XPTransaction.objects.filter(
                user=self.member, event_key=FIRMWARE_TEST_REVIEWED
            ).count(),
            1,
        )

        with self.captureOnCommitCallbacks(execute=True):
            decide_verification_report(
                report.pk,
                reviewer,
                decision=VerificationReport.Status.PUBLISHED,
            )
        self.assertEqual(
            XPTransaction.objects.filter(
                user=self.member, event_key=FIRMWARE_TEST_REVIEWED
            ).count(),
            1,
        )

    def test_public_firmware_page_displays_published_feedback_and_brand_drivers(self):
        """Public firmware page displays published feedback and brand drivers."""
        DeviceDriver.objects.create(
            name="Northstar USB driver",
            slug="northstar-usb-driver",
            provider_name="Northstar",
            brand=self.brand,
            source_url="https://support.example.test/driver",
            is_active=True,
        )
        report = self._submit_report()
        report.status = VerificationReport.Status.PUBLISHED
        report.reviewed_at = timezone.now()
        report.save(update_fields=["status", "reviewed_at"])

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Read-back booted and reached the home screen.")
        self.assertContains(response, "Northstar USB driver")
        self.assertContains(response, reverse("firmwares:driver_directory"))
