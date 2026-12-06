"""Admin registrations for scanner findings and exclusions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.forms import ModelForm
from django.http import Http404, HttpRequest, HttpResponse
from django.utils.translation import gettext_lazy as _

from apps.ads.services import scanner
from apps.core.admin_base import (
    BADGE_APPROVAL,
    ActionVariant,
    ConfirmForm,
    ModelAdmin,
    NoAddModelAdmin,
    action,
    change_url,
    confirm_dialog,
    display,
    htmx_redirect,
    return_url,
)
from apps.core.admin_filters import (
    BooleanRadioFilter,
    ChoicesDropdownFilter,
    RangeDateTimeFilter,
)

from .admin_common import BADGE_REVIEW
from .models import (
    AutoAdsScanResult,
    ScanDiscovery,
    TemplateAdExclusion,
)


# Template scans: discoveries are reviewed through the scanner service
# --------------------------------------------------------------------------
@admin.register(AutoAdsScanResult)
class AutoAdsScanResultAdmin(NoAddModelAdmin):
    """Review recommendations from template scans."""

    list_display = ("template_path", "score", "review_badge", "applied", "created_at")
    list_filter = (
        ("review_status", ChoicesDropdownFilter),
        ("applied", BooleanRadioFilter),
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = ("template_path", "recommendation")
    readonly_fields = (
        "template_path",
        "suggested_placements",
        "content_analysis",
        "recommendation",
        "score",
        "review_status",
        "reviewed_by",
        "reviewed_at",
        "created_at",
    )

    @display(description=_("Review"), ordering="review_status", label=BADGE_REVIEW)
    def review_badge(self, obj: AutoAdsScanResult) -> tuple[str, str]:
        """Return the scan review status and its display label."""
        return obj.review_status, str(
            dict(AutoAdsScanResult.ReviewStatus.choices).get(
                obj.review_status, obj.review_status
            )
        )


@admin.register(ScanDiscovery)
class ScanDiscoveryAdmin(ModelAdmin):
    """Review placement discoveries from automatic template scans."""

    list_display = (
        "placement_code",
        "placement_name",
        "zone",
        "confidence",
        "status_badge",
        "reviewed_by",
        "reviewed_at",
    )
    list_filter = (("status", ChoicesDropdownFilter), "zone")
    search_fields = ("placement_code", "placement_name", "description")
    list_select_related = ("reviewed_by",)
    readonly_fields = (
        "scan_result",
        "status",
        "reviewed_by",
        "reviewed_at",
        "placement",
    )
    actions = ("approve_selected", "reject_selected")
    actions_row = ("approve", "reject")
    actions_detail = ("approve", "reject")

    @display(description=_("Status"), ordering="status", label=BADGE_APPROVAL)
    def status_badge(self, obj: ScanDiscovery) -> tuple[str, str]:
        """Return the discovery status and its display label."""
        return obj.status, str(
            dict(ScanDiscovery.Status.choices).get(obj.status, obj.status)
        )

    @staticmethod
    def _count(
        decide: Callable[[int, Any], dict[str, Any]],
        queryset: QuerySet[ScanDiscovery],
        user: Any,
    ) -> tuple[int, int]:
        done = failed = 0
        for pk in queryset.values_list("pk", flat=True):
            if decide(pk, user)["status"] == "success":
                done += 1
            else:
                failed += 1
        return done, failed

    @action(description=_("Approve selected discoveries"), permissions=["change"])
    def approve_selected(
        self, request: HttpRequest, queryset: QuerySet[ScanDiscovery]
    ) -> None:
        """Approve each pending discovery in the selection."""
        done, failed = self._count(scanner.approve_discovery, queryset, request.user)
        self.message_user(
            request,
            _("Approved %(done)d discoveries; %(failed)d were not pending.")
            % {"done": done, "failed": failed},
        )

    @action(description=_("Reject selected discoveries"), permissions=["change"])
    def reject_selected(
        self, request: HttpRequest, queryset: QuerySet[ScanDiscovery]
    ) -> None:
        """Reject each pending discovery in the selection."""
        done, failed = self._count(scanner.reject_discovery, queryset, request.user)
        self.message_user(
            request,
            _("Rejected %(done)d discoveries; %(failed)d were not pending.")
            % {"done": done, "failed": failed},
        )

    def _review(
        self,
        request: HttpRequest,
        object_id: str,
        decide: Callable[[int, Any], dict[str, Any]],
        success: str,
    ) -> HttpResponse:
        discovery = self.get_object(request, object_id)
        if discovery is None:
            raise Http404
        if decide(discovery.pk, request.user)["status"] == "success":
            self.log_change(request, discovery, success)
            self.message_user(request, success, messages.SUCCESS)
        else:
            self.message_user(
                request, _("This discovery was already reviewed."), messages.ERROR
            )
        return htmx_redirect(return_url(request, change_url(self, discovery.pk)))

    @action(
        description=_("Approve"),
        icon="check_circle",
        variant=ActionVariant.SUCCESS,
        permissions=["change"],
        dialog=confirm_dialog(
            _("Approve this placement?"),
            _("An active ad placement is created from this discovery."),
            submit=_("Approve"),
        ),
    )
    def approve(
        self, request: HttpRequest, _form: ConfirmForm, object_id: str
    ) -> HttpResponse:
        """Approve one discovery through the scanner service."""
        return self._review(
            request, object_id, scanner.approve_discovery, str(_("Placement approved."))
        )

    @action(
        description=_("Reject"),
        icon="cancel",
        permissions=["change"],
        dialog=confirm_dialog(_("Reject this placement?"), submit=_("Reject")),
    )
    def reject(
        self, request: HttpRequest, _form: ConfirmForm, object_id: str
    ) -> HttpResponse:
        """Reject one discovery through the scanner service."""
        return self._review(
            request, object_id, scanner.reject_discovery, str(_("Placement rejected."))
        )


@admin.register(TemplateAdExclusion)
class TemplateAdExclusionAdmin(ModelAdmin):
    """Maintain templates excluded from automatic ad placement."""

    list_display = ("template_path", "reason", "excluded_by", "created_at")
    search_fields = ("template_path", "reason")
    readonly_fields = ("excluded_by",)

    def save_model(
        self,
        request: HttpRequest,
        obj: TemplateAdExclusion,
        form: ModelForm,
        change: bool,
    ) -> None:
        if not isinstance(request.user, get_user_model()):
            raise PermissionDenied("An authenticated administrator is required.")
        if not change and obj.excluded_by is None:
            obj.excluded_by = request.user
        super().save_model(request, obj, form, change)


# --------------------------------------------------------------------------
