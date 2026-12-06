"""Resolve enabled affiliate links when the feature is available."""

from __future__ import annotations

from django.db import DatabaseError

from apps.ads.models import AdsSettings, AffiliateLink, AffiliateSource


def affiliate_enabled() -> bool:
    """Return whether affiliate links are enabled, defaulting off on DB errors."""
    try:
        ss = AdsSettings.get_solo()
        return bool(getattr(ss, "affiliate_enabled", False))
    except DatabaseError:
        return False


def resolve_link(name: str, source_name: str) -> str | None:
    """Return an enabled link URL matching its link and source names."""
    if not affiliate_enabled():
        return None
    source = AffiliateSource.objects.filter(name=source_name, is_enabled=True).first()
    if not source:
        return None
    link = AffiliateLink.objects.filter(
        source=source, name=name, is_enabled=True
    ).first()
    return link.url if link else None
