"""Admin registrations for ad networks, events and rewarded ads."""

from __future__ import annotations

from typing import Any

from django import forms
from django.contrib import admin
from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _

from apps.ads import rewarded
from apps.core.admin_base import (
    ReadOnlyModelAdmin,
    TabularInline,
    display,
)
from apps.core.admin_filters import (
    BooleanRadioFilter,
    ChoicesDropdownFilter,
    RangeDateTimeFilter,
    RelatedDropdownFilter,
)

from .admin_common import (
    AUDIT_FIELDSET,
    BADGE_LIVE_STATE,
    BADGE_STATE,
    BADGE_VIEW_STATUS,
    SOFT_DELETE_FIELDS,
    AuditedModelAdmin,
    _on_off,
)
from .models import (
    AdEvent,
    AdNetwork,
    AdUnit,
    RewardedAdConfig,
    RewardedAdGrant,
    RewardedAdView,
)


@admin.register(AdEvent)
class AdEventAdmin(ReadOnlyModelAdmin):
    """Review immutable ad delivery events."""

    list_display = (
        "event_type",
        "campaign",
        "placement",
        "creative",
        "page_url",
        "created_at",
    )
    list_filter = (
        ("event_type", ChoicesDropdownFilter),
        ("campaign", RelatedDropdownFilter),
        ("created_at", RangeDateTimeFilter),
    )
    readonly_fields = (
        "event_type",
        "campaign",
        "placement",
        "creative",
        "user",
        "request_meta",
        "page_url",
        "referrer_url",
        "created_at",
    )
    date_hierarchy = "created_at"
    list_select_related = ("campaign", "placement", "creative")


# --------------------------------------------------------------------------
# Networks and units
# --------------------------------------------------------------------------
class AdUnitInline(TabularInline):
    """Edit ad units as part of their parent network."""

    model = AdUnit
    tab = True
    fields = (
        "name",
        "unit_id",
        "ad_format",
        "size_label",
        "is_enabled",
        "estimated_cpm",
    )
    exclude = SOFT_DELETE_FIELDS


class WriteOnlyCredentialsForm(forms.ModelForm):
    """Ad-network and affiliate credentials: write-only, always encrypted.

    The ``api_key``/``api_secret`` model fields hold Fernet ciphertext, so they are
    never edited directly. The ``new_*`` fields go through the model setters; when
    ``FERNET_KEY`` is missing the form shows an error and nothing is saved.
    """

    new_api_key = forms.CharField(
        label=_("API key"),
        required=False,
        strip=False,
        widget=forms.PasswordInput(
            render_value=False, attrs={"autocomplete": "new-password"}
        ),
    )
    new_api_secret = forms.CharField(
        label=_("API secret"),
        required=False,
        strip=False,
        widget=forms.PasswordInput(
            render_value=False, attrs={"autocomplete": "new-password"}
        ),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for stored, field in (
            ("api_key", "new_api_key"),
            ("api_secret", "new_api_secret"),
        ):
            if getattr(self.instance, stored, ""):
                self.fields[field].help_text = _(
                    "A value is stored (encrypted). Leave blank to keep it."
                )

    def clean(self) -> dict[str, Any]:
        cleaned: dict[str, Any] = super().clean() or {}
        for field, setter in (
            ("new_api_key", self.instance.set_api_key),
            ("new_api_secret", self.instance.set_api_secret),
        ):
            value = cleaned.get(field)
            if not value:
                continue
            try:
                setter(value)
            except ImproperlyConfigured:
                self.add_error(
                    field,
                    _(
                        "Credentials cannot be encrypted because FERNET_KEY is not "
                        "configured on the server. Nothing was saved."
                    ),
                )
        return cleaned


@admin.register(AdNetwork)
class AdNetworkAdmin(AuditedModelAdmin):
    """Manage ad-network configuration, credentials, and capabilities."""

    form = WriteOnlyCredentialsForm
    list_display = (
        "name",
        "network_type",
        "network_state",
        "priority",
        "supports_display",
        "supports_video",
        "supports_rewarded",
        "last_sync_at",
    )
    list_filter = (
        ("network_type", ChoicesDropdownFilter),
        ("is_enabled", BooleanRadioFilter),
        ("supports_display", BooleanRadioFilter),
        ("supports_video", BooleanRadioFilter),
        ("supports_rewarded", BooleanRadioFilter),
    )
    search_fields = ("name", "publisher_id")
    inlines = (AdUnitInline,)
    readonly_fields = ("created_by", "updated_by", "last_sync_at", "sync_status")
    fieldsets = (
        (None, {"fields": ("name", "network_type", "is_enabled", "priority")}),
        (
            _("Authentication"),
            {
                "classes": ("tab",),
                "fields": ("publisher_id", "new_api_key", "new_api_secret"),
            },
        ),
        (
            _("Scripts"),
            {"classes": ("tab",), "fields": ("header_script", "body_script")},
        ),
        (
            _("Capabilities"),
            {
                "classes": ("tab",),
                "fields": (
                    "supports_display",
                    "supports_native",
                    "supports_video",
                    "supports_rewarded",
                    "supports_auto_ads",
                    "revenue_share_percent",
                ),
            },
        ),
        (
            _("Advanced"),
            {"classes": ("tab",), "fields": ("config", "last_sync_at", "sync_status")},
        ),
        AUDIT_FIELDSET,
    )

    @display(description=_("State"), ordering="is_enabled", label=BADGE_STATE)
    def network_state(self, obj: AdNetwork) -> tuple[str, str]:
        """Return whether the ad network is enabled."""
        return _on_off(obj.is_enabled)


@admin.register(AdUnit)
class AdUnitAdmin(AuditedModelAdmin):
    """Manage the inventory units exposed by ad networks."""

    list_display = (
        "name",
        "network",
        "unit_id",
        "ad_format",
        "size_label",
        "is_enabled",
        "estimated_cpm",
        "fill_rate",
    )
    list_filter = (
        ("network", RelatedDropdownFilter),
        ("ad_format", ChoicesDropdownFilter),
        ("is_enabled", BooleanRadioFilter),
    )
    search_fields = ("name", "unit_id", "network__name")
    list_select_related = ("network",)
    raw_id_fields = ("network",)


# --------------------------------------------------------------------------
# Rewarded ads
# --------------------------------------------------------------------------
@admin.register(RewardedAdConfig)
class RewardedAdConfigAdmin(AuditedModelAdmin):
    """Disabled by default: a rewarded ad needs a placement before it can go live."""

    list_display = (
        "name",
        "reward_type",
        "reward_amount",
        "live_state",
        "cooldown_minutes",
        "daily_limit_per_user",
        "monthly_limit_per_user",
    )
    list_filter = (
        ("reward_type", ChoicesDropdownFilter),
        ("is_enabled", BooleanRadioFilter),
        ("network", RelatedDropdownFilter),
    )
    search_fields = ("name", "reward_description")
    raw_id_fields = ("placement", "network", "ad_unit")
    readonly_fields = (*AuditedModelAdmin.readonly_fields, "availability")
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "name",
                    "placement",
                    "network",
                    "ad_unit",
                    "is_enabled",
                    "availability",
                )
            },
        ),
        (
            _("Reward"),
            {
                "classes": ("tab",),
                "fields": (
                    "reward_type",
                    "reward_amount",
                    "reward_description",
                    "valid_hours",
                ),
            },
        ),
        (
            _("Limits"),
            {
                "classes": ("tab",),
                "fields": (
                    "min_watch_seconds",
                    "cooldown_minutes",
                    "daily_limit_per_user",
                    "monthly_limit_per_user",
                ),
            },
        ),
        AUDIT_FIELDSET,
    )

    @display(description=_("State"), label=BADGE_LIVE_STATE)
    def live_state(self, obj: RewardedAdConfig) -> tuple[str, str]:
        """Return whether rewarded ads are disabled, unconfigured, or live."""
        if not obj.is_enabled:
            return "off", str(_("Disabled"))
        if rewarded.unavailable_reason(obj):
            return "setup", str(_("Not configured"))
        return "live", str(_("Live"))

    @display(description=_("Availability to users"))
    def availability(self, obj: RewardedAdConfig) -> str:
        """Explain whether a user can start this rewarded ad."""
        if obj.pk is None:
            return str(_("Save first."))
        return rewarded.unavailable_reason(obj) or str(
            _("Live: users can start this rewarded ad.")
        )


@admin.register(RewardedAdView)
class RewardedAdViewAdmin(ReadOnlyModelAdmin):
    """Every watch with its server-measured time and abuse flags."""

    list_display = (
        "user",
        "config",
        "status_badge",
        "reward_granted",
        "reward_type",
        "reward_amount",
        "watched_seconds",
        "is_flagged",
        "created_at",
    )
    list_filter = (
        ("status", ChoicesDropdownFilter),
        ("reward_granted", BooleanRadioFilter),
        ("is_flagged", BooleanRadioFilter),
        ("config", RelatedDropdownFilter),
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = ("user__email", "user__username")
    list_select_related = ("user", "config")
    readonly_fields = (
        "user",
        "config",
        "started_at",
        "expires_at",
        "last_heartbeat_at",
        "heartbeat_count",
        "accrued_ms",
        "early_attempts",
        "completed_at",
        "watch_duration_seconds",
        "status",
        "reward_granted",
        "reward_type",
        "reward_amount",
        "reward_note",
        "flags",
        "is_flagged",
        "page_url",
        "created_at",
    )
    exclude = ("token_digest",)

    @display(description=_("Status"), ordering="status", label=BADGE_VIEW_STATUS)
    def status_badge(self, obj: RewardedAdView) -> tuple[str, str]:
        """Return the rewarded-ad view's status and display label."""
        return obj.status, str(
            dict(RewardedAdView.Status.choices).get(obj.status, obj.status)
        )

    @display(description=_("Watched (s)"), ordering="accrued_ms")
    def watched_seconds(self, obj: RewardedAdView) -> int:
        """Return the server-accrued watch duration in seconds."""
        return obj.accrued_ms // 1000


@admin.register(RewardedAdGrant)
class RewardedAdGrantAdmin(ReadOnlyModelAdmin):
    """Extra downloads and ad-free periods earned by rewarded ads."""

    list_display = ("user", "kind", "amount", "expires_at", "created_at")
    list_filter = (("kind", ChoicesDropdownFilter), ("expires_at", RangeDateTimeFilter))
    search_fields = ("user__email", "user__username")
    list_select_related = ("user",)


# --------------------------------------------------------------------------
