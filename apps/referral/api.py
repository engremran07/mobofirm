"""Public contract of the referral app, reached through ``AppService.get("referral")``."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from apps.referral import services
from apps.referral.erasure import ErasureReport, anonymise_user


def signup_referral_enabled() -> bool:
    """Whether signup forms should accept referral codes."""
    return services.get_settings().enabled


def resolve_signup_referral_code(value: str) -> str | None:
    """Return the canonical active referral code for signup validation."""
    code = services.find_code(value)
    return code.code if code is not None else None


def capture_signup_referral_code(request: HttpRequest, value: str) -> bool:
    """Capture a validated referral code in the signup session."""
    return services.capture_code(request, value)


def referral_code_for(user: Any) -> str:
    """The user's referral code (created on first use), or '' while referrals are off.

    Used by distribution to append ``?ref=<code>`` to shared links, so sign-ups that
    follow a share are credited to that account by the normal referral flow.
    """
    if user is None or not getattr(user, "pk", None):
        return ""
    if not services.get_settings().enabled:
        return ""
    return services.get_or_create_code(user).code


__all__ = [
    "ErasureReport",
    "anonymise_user",
    "capture_signup_referral_code",
    "referral_code_for",
    "resolve_signup_referral_code",
    "signup_referral_enabled",
]
