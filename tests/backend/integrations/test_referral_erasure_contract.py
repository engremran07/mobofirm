"""Account erasure through the public referral AppService contract."""

from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.referral.api import anonymise_user
from apps.referral.erasure import ErasureReport
from apps.referral.models import Referral, ReferralCode
from apps.users.models import CustomUser
from apps.users.services import erasure


def make_user(name: str, **fields):
    """Make user."""
    return CustomUser.objects.create_user(
        username=name, email=f"{name}@example.test", password="Pass-12345!", **fields
    )


class ReferralErasureContractTests(TestCase):
    """Referral erasure contract tests."""

    def test_erasure_removes_network_metadata_but_preserves_reward_audit(self):
        """Erasure removes network metadata but preserves reward audit."""
        user = make_user("referral-erased")
        referrer = make_user("referral-referrer")
        invitee = make_user("referral-invitee")
        operator = make_user(
            "referral-erasure-operator", is_staff=True, is_superuser=True
        )
        user_code = ReferralCode.objects.create(
            user=user, code="ERASE123", network_hash="a" * 64
        )
        referrer_code = ReferralCode.objects.create(
            user=referrer, code="REFERRER1", network_hash="b" * 64
        )
        verified_at = timezone.now() - timedelta(days=2)
        rewarded_at = timezone.now() - timedelta(days=1)
        invitee_referral = Referral.objects.create(
            referrer=referrer,
            invitee=user,
            code=referrer_code.code,
            status=Referral.Status.REWARDED,
            signup_network_hash="c" * 64,
            email_verified_at=verified_at,
            qualified_at=verified_at,
            qualifying_kind="firmware",
            reward_credits=125,
            rewarded_at=rewarded_at,
        )
        referrer_referral = Referral.objects.create(
            referrer=user,
            invitee=invitee,
            code=user_code.code,
            signup_network_hash="d" * 64,
            email_verified_at=verified_at,
        )

        result = erasure.anonymize_account(
            user, actor=operator, reason="Subject request"
        )

        self.assertIn("referral", result.receipt["apps"])
        self.assertNotIn("referral", result.receipt["gaps"])
        self.assertEqual(
            result.receipt["apps"]["referral"],
            {"referral_codes_deleted": 1, "referrals_scrubbed": 2},
        )
        self.assertFalse(ReferralCode.objects.filter(pk=user_code.pk).exists())
        self.assertTrue(ReferralCode.objects.filter(pk=referrer_code.pk).exists())
        for referral in (invitee_referral, referrer_referral):
            referral.refresh_from_db()
            self.assertEqual(referral.code, "")
            self.assertEqual(referral.signup_network_hash, "")
            self.assertIsNone(referral.email_verified_at)

        invitee_referral.refresh_from_db()
        self.assertEqual(invitee_referral.status, Referral.Status.REWARDED)
        self.assertEqual(invitee_referral.reward_credits, 125)
        self.assertEqual(invitee_referral.rewarded_at, rewarded_at)
        self.assertEqual(invitee_referral.qualified_at, verified_at)

        self.assertEqual(anonymise_user(user), ErasureReport())
