"""Admin registrations for affiliate links and sources."""

from __future__ import annotations

from django.contrib import admin

from apps.core.admin_filters import (
    BooleanRadioFilter,
    RelatedDropdownFilter,
)

from .admin_common import AuditedModelAdmin
from .models import (
    AffiliateLink,
    AffiliateSource,
)


@admin.register(AffiliateSource)
class AffiliateSourceAdmin(AuditedModelAdmin):
    """Manage affiliate source networks."""

    list_display = ("name", "network", "base_url", "is_enabled", "locked", "updated_at")
    list_filter = (
        "network",
        ("is_enabled", BooleanRadioFilter),
        ("locked", BooleanRadioFilter),
    )
    search_fields = ("name", "network", "base_url")


@admin.register(AffiliateLink)
class AffiliateLinkAdmin(AuditedModelAdmin):
    """Manage affiliate destination links."""

    list_display = (
        "name",
        "source",
        "affiliate_url",
        "is_active",
        "locked",
        "usage_count",
    )
    list_filter = (
        ("source", RelatedDropdownFilter),
        ("is_active", BooleanRadioFilter),
        ("locked", BooleanRadioFilter),
    )
    search_fields = ("name", "affiliate_url", "target_url", "source__name")
    list_select_related = ("source",)
    raw_id_fields = ("source",)
