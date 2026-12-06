"""Admin registrations for ad placements, campaigns, creatives and assignments."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from django import forms
from django.contrib import admin
from django.db.models import Count, Q, QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from apps.ads.services import markup, placement_manager
from apps.ads.zones import ZONE_CHOICES
from apps.core.admin_base import (
    TabularInline,
    action,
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
    AuditedModelAdmin,
    _on_off,
)
from .models import (
    AdCreative,
    AdPlacement,
    Campaign,
    PlacementAssignment,
)


# Placements, campaigns and creatives
# --------------------------------------------------------------------------
class PlacementAssignmentInline(TabularInline):
    """Creatives that fill this placement; weight sets how often each is shown."""

    model = PlacementAssignment
    fk_name = "placement"
    extra = 0
    tab = True
    fields = ("creative", "weight", "is_enabled", "is_active", "locked")
    raw_id_fields = ("creative",)

    def get_queryset(self, request: HttpRequest) -> QuerySet[PlacementAssignment]:
        return super().get_queryset(request).filter(is_deleted=False)


class AdPlacementForm(forms.ModelForm):
    """A zone is only valid where the template (or the shared layout) declares it."""

    def clean(self) -> dict[str, Any]:
        cleaned: dict[str, Any] = super().clean() or {}
        zone = cleaned.get("zone")
        template_path = (cleaned.get("template_reference") or "").strip()
        if zone:
            declared = (
                placement_manager.declared_zones(template_path)
                if template_path
                else placement_manager.site_wide_zones()
            )
            if zone not in declared:
                self.add_error(
                    "zone",
                    _(
                        "%(where)s does not declare this zone, so an ad would never "
                        "show. Pick a zone it declares or change the template."
                    )
                    % {"where": template_path or _("The shared layout")},
                )
        return cleaned


@admin.register(AdPlacement)
class AdPlacementAdmin(AuditedModelAdmin):
    """Manage placement zones and their creative assignments."""

    form = AdPlacementForm
    list_display = (
        "name",
        "zone",
        "template_reference",
        "device_target",
        "placement_state",
        "live_creatives",
        "updated_at",
    )
    list_filter = (
        ("zone", ChoicesDropdownFilter),
        ("device_target", ChoicesDropdownFilter),
        ("is_enabled", BooleanRadioFilter),
        ("is_active", BooleanRadioFilter),
        ("locked", BooleanRadioFilter),
        "context",
    )
    search_fields = (
        "name",
        "slug",
        "code",
        "context",
        "page_context",
        "template_reference",
    )
    inlines = (PlacementAssignmentInline,)
    raw_id_fields = ("fallback_creative",)
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    actions = ("switch_on", "switch_off")
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "name",
                    "code",
                    "slug",
                    "description",
                    ("is_enabled", "is_active", "locked"),
                )
            },
        ),
        (
            _("Where it shows"),
            {
                "classes": ("tab",),
                "description": _(
                    "Pages declare layout zones. Choose the zone and, to limit it to "
                    "one page, its template path (empty = every page that declares the "
                    "zone). "
                    "The Placement manager lists the templates and their zones."
                ),
                "fields": ("zone", "template_reference", "device_target"),
            },
        ),
        (
            _("Automatic spacing"),
            {
                "classes": ("tab",),
                "description": _(
                    "For the automatic zones: “In article (between paragraphs)” "
                    "inserts ads between the paragraphs of a blog post, and “Between "
                    "list items” inserts a Sponsored tile of the same size into "
                    "brand, model, chipset, tag and firmware grids. Positions are "
                    "detected from the content; "
                    "these numbers only tune them (0 = built-in default: article first "
                    "after paragraph 3, then every 4, at most 3, needs 5 paragraphs; "
                    "grid after tile 8, then every 8, at most 2, needs 9 tiles). An ad "
                    "is never in the first paragraph, next to a heading, inside "
                    "lists, tables, figures or code, or the last tile. Switch the "
                    "placement off to turn "
                    "the automatic ads off for that page."
                ),
                "fields": (
                    "auto_first_after",
                    "auto_every",
                    "auto_max",
                    "auto_min_items",
                ),
            },
        ),
        (
            _("Content"),
            {
                "classes": ("tab",),
                "fields": (
                    "allowed_types",
                    "allowed_sizes",
                    "fallback_creative",
                    "context",
                    "page_context",
                ),
            },
        ),
        AUDIT_FIELDSET,
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[AdPlacement]:
        return (
            super()
            .get_queryset(request)
            .filter(is_deleted=False)
            .annotate(
                live_creative_count=Count(
                    "assignments",
                    filter=Q(
                        assignments__is_enabled=True,
                        assignments__is_active=True,
                        assignments__is_deleted=False,
                    ),
                )
            )
        )

    @display(description=_("State"), ordering="is_enabled", label=BADGE_STATE)
    def placement_state(self, obj: AdPlacement) -> tuple[str, str]:
        """Return the placement's lock and activation state."""
        if obj.locked:
            return "locked", str(_("Locked"))
        return _on_off(obj.is_enabled and obj.is_active)

    @display(description=_("Creatives"), ordering="live_creative_count")
    def live_creatives(self, obj: Any) -> int:
        """Return the count of active creatives assigned to the placement."""
        return int(getattr(obj, "live_creative_count", 0))

    @action(description=_("Switch on selected placements"), permissions=["change"])
    def switch_on(self, request: HttpRequest, queryset: QuerySet[AdPlacement]) -> None:
        """Enable the selected placements."""
        count = queryset.update(is_enabled=True)
        self.message_user(request, _("%(n)d placements switched on.") % {"n": count})

    @action(description=_("Switch off selected placements"), permissions=["change"])
    def switch_off(self, request: HttpRequest, queryset: QuerySet[AdPlacement]) -> None:
        """Disable the selected placements."""
        count = queryset.update(is_enabled=False)
        self.message_user(request, _("%(n)d placements switched off.") % {"n": count})


@admin.register(Campaign)
class CampaignAdmin(AuditedModelAdmin):
    """Manage campaign schedules, targeting, and activation."""

    list_display = (
        "name",
        "type",
        "campaign_state",
        "priority",
        "weight",
        "daily_cap",
        "total_cap",
        "start_at",
        "end_at",
    )
    list_filter = (
        ("type", ChoicesDropdownFilter),
        ("is_active", BooleanRadioFilter),
        "ad_network",
        ("start_at", RangeDateTimeFilter),
    )
    search_fields = ("name",)
    raw_id_fields = ("promotion",)
    actions = ("activate", "pause")
    fieldsets = (
        (None, {"fields": ("name", "type", "ad_network", "is_active", "locked")}),
        (
            _("Schedule and limits"),
            {
                "classes": ("tab",),
                "fields": (
                    "start_at",
                    "end_at",
                    "daily_cap",
                    "total_cap",
                    "budget",
                    "priority",
                    "weight",
                ),
            },
        ),
        (
            _("Targeting and offer"),
            {"classes": ("tab",), "fields": ("targeting_rules", "promotion")},
        ),
        AUDIT_FIELDSET,
    )

    @display(description=_("State"), ordering="is_active", label=BADGE_LIVE_STATE)
    def campaign_state(self, obj: Campaign) -> tuple[str, str]:
        """Return whether the campaign is live, scheduled, or paused."""
        if obj.is_live():
            return "live", str(_("Live"))
        return (
            ("setup", str(_("Scheduled")))
            if obj.is_active
            else (
                "off",
                str(_("Paused")),
            )
        )

    @action(description=_("Activate selected campaigns"), permissions=["change"])
    def activate(self, request: HttpRequest, queryset: QuerySet[Campaign]) -> None:
        """Activate the selected campaigns."""
        self.message_user(
            request,
            _("%(n)d campaigns activated.") % {"n": queryset.update(is_active=True)},
        )

    @action(description=_("Pause selected campaigns"), permissions=["change"])
    def pause(self, request: HttpRequest, queryset: QuerySet[Campaign]) -> None:
        """Pause the selected campaigns."""
        self.message_user(
            request,
            _("%(n)d campaigns paused.") % {"n": queryset.update(is_active=False)},
        )


class AdCreativeForm(forms.ModelForm):
    """Each creative type needs its own content, and markup must pass the allowlist."""

    def clean(self) -> dict[str, Any]:
        cleaned: dict[str, Any] = super().clean() or {}
        kind = cleaned.get("creative_type")
        html = cleaned.get("html") or cleaned.get("html_code") or ""
        script = cleaned.get("script_code") or ""
        if kind == "banner" and not cleaned.get("image_url"):
            self.add_error("image_url", _("A banner needs an image URL."))
        if kind in {"html", "native"} and not html.strip():
            self.add_error("html", _("This creative type needs HTML."))
        if kind == "script" and not script.strip():
            self.add_error("script_code", _("A script creative needs script code."))
        for name, value in (
            ("html", cleaned.get("html")),
            ("html_code", cleaned.get("html_code")),
            ("script_code", script),
        ):
            if value and not markup.validate_ad_creative_code(value):
                self.add_error(
                    name,
                    _(
                        "Rejected: scripts must be https from an approved ad host, and "
                        "event handlers, style attributes and javascript: URLs are not "
                        "allowed."
                    ),
                )
        return cleaned


@admin.register(AdCreative)
class AdCreativeAdmin(AuditedModelAdmin):
    """Manage ad creatives and their placement content."""

    form = AdCreativeForm
    list_display = (
        "name",
        "campaign",
        "creative_type",
        "is_active",
        "locked",
        "weight",
    )
    list_filter = (
        ("creative_type", ChoicesDropdownFilter),
        ("is_active", BooleanRadioFilter),
        ("locked", BooleanRadioFilter),
        ("campaign", RelatedDropdownFilter),
    )
    search_fields = ("name", "campaign__name")
    list_select_related = ("campaign",)
    raw_id_fields = ("campaign",)
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "campaign",
                    "name",
                    "creative_type",
                    "weight",
                    ("is_enabled", "is_active", "locked"),
                )
            },
        ),
        (
            _("Banner"),
            {
                "classes": ("tab",),
                "fields": ("image_url", "click_url", "tracking_params"),
            },
        ),
        (
            _("Sponsored tile text"),
            {
                "classes": ("tab",),
                "description": _(
                    "In listings the ad appears as a labelled “Sponsored” tile "
                    "the size of its neighbours. A banner creative then shows its "
                    "image, this headline and tagline (no internal name is ever "
                    "shown). HTML, native and script creatives are shown inside "
                    "the tile, clipped to its size."
                ),
                "fields": ("headline", "tagline"),
            },
        ),
        (
            _("HTML or script"),
            {"classes": ("tab",), "fields": ("html", "html_code", "script_code")},
        ),
        AUDIT_FIELDSET,
    )


@admin.register(PlacementAssignment)
class PlacementAssignmentAdmin(AuditedModelAdmin):
    """Manage creative assignments to ad placements."""

    list_display = (
        "placement",
        "placement_zone",
        "creative",
        "weight",
        "is_enabled",
        "is_active",
        "locked",
    )
    list_filter = (
        ("placement", RelatedDropdownFilter),
        ("creative", RelatedDropdownFilter),
        ("is_enabled", BooleanRadioFilter),
        ("is_active", BooleanRadioFilter),
        ("locked", BooleanRadioFilter),
    )
    raw_id_fields = ("placement", "creative")

    @display(description=_("Zone"), ordering="placement__zone")
    def placement_zone(self, obj: PlacementAssignment) -> str:
        """Return the human-readable zone for the assigned placement."""
        return dict(ZONE_CHOICES).get(obj.placement.zone, obj.placement.zone) or "-"

    def get_queryset(self, request: HttpRequest) -> QuerySet[PlacementAssignment]:
        return (
            super()
            .get_queryset(request)
            .filter(is_deleted=False)
            .select_related("placement", "creative")
        )
