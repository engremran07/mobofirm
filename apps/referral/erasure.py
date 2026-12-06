"""Account-erasure contract for referral-owned personal metadata."""

from __future__ import annotations

from dataclasses import dataclass

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q

from apps.referral.models import Referral, ReferralCode


@dataclass(frozen=True)
class ErasureReport:
    """Counts of referral records deleted or scrubbed for an erased account."""

    referral_codes_deleted: int = 0
    referrals_scrubbed: int = 0


def anonymise_user(user: AbstractBaseUser) -> ErasureReport:
    """Remove personal referral metadata while retaining reward and eligibility history."""
    with transaction.atomic():
        referral_codes_deleted, _ = ReferralCode.objects.filter(
            user_id=user.pk
        ).delete()
        referrals_scrubbed = (
            Referral.objects.filter(Q(referrer_id=user.pk) | Q(invitee_id=user.pk))
            .exclude(code="", signup_network_hash="", email_verified_at__isnull=True)
            .update(code="", signup_network_hash="", email_verified_at=None)
        )

    return ErasureReport(
        referral_codes_deleted=referral_codes_deleted,
        referrals_scrubbed=referrals_scrubbed,
    )
