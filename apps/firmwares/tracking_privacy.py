from __future__ import annotations

from datetime import date
from typing import Literal

from django.utils import timezone
from django.utils.crypto import salted_hmac

IdentifierKind = Literal["ip", "user_agent"]


def daily_identifier_hash(
    value: str, *, kind: IdentifierKind, day: date | None = None
) -> str:
    """Return a project-keyed identifier hash scoped to one local calendar day."""
    if not value:
        return ""
    date_bucket = day or timezone.localdate()
    return salted_hmac(
        f"apps.firmwares.analytics.{kind}.{date_bucket.isoformat()}",
        value,
        algorithm="sha256",
    ).hexdigest()
