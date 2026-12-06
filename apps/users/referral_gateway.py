"""Optional signup integration with the referral app's public contract."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.http import HttpRequest

from apps.core.app_service import AppService


def _referral_export(name: str) -> Callable[..., Any] | None:
    exported = AppService.export("referral", name)
    return exported if callable(exported) else None


def signup_referral_enabled() -> bool:
    enabled = _referral_export("signup_referral_enabled")
    return bool(enabled()) if enabled is not None else False


def resolve_signup_referral_code(value: str) -> str | None:
    resolve = _referral_export("resolve_signup_referral_code")
    return resolve(value) if resolve is not None else None


def capture_signup_referral_code(request: HttpRequest, value: str) -> bool:
    capture = _referral_export("capture_signup_referral_code")
    return bool(capture(request, value)) if capture is not None else False
