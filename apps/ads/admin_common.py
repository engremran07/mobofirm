"""Shared helpers and constants for ads admin registrations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from django.forms import ModelForm
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from apps.core.admin_base import (
    BADGE_APPROVAL,
    ModelAdmin,
)

if TYPE_CHECKING:
    from django.contrib.admin.options import _FieldOpts
    from django_stubs_ext import StrOrPromise

SOFT_DELETE_FIELDS = ("is_deleted", "deleted_at", "deleted_by")
AUDIT_FIELDSET: tuple[StrOrPromise, _FieldOpts] = (
    _("Audit"),
    {"classes": ("tab",), "fields": ("created_by", "updated_by")},
)
BADGE_REVIEW: dict[str, str] = {
    **BADGE_APPROVAL,
    "partial": "info",
    "excluded": "info",
}
BADGE_VIEW_STATUS: dict[str, str] = {
    "started": "info",
    "completed": "success",
    "failed": "danger",
    "skipped": "warning",
    "expired": "warning",
    "rejected": "danger",
    "error": "danger",
}
BADGE_LIVE_STATE: dict[str, str] = {
    "live": "success",
    "setup": "warning",
    "off": "danger",
}
BADGE_STATE: dict[str, str] = {
    "enabled": "success",
    "disabled": "danger",
    "locked": "warning",
}


class AuditedModelAdmin(ModelAdmin):
    """Soft-deletable, audited ad records: hidden delete bookkeeping, stamped
    authors."""

    exclude = SOFT_DELETE_FIELDS
    readonly_fields: ClassVar[list[str] | tuple[str, ...]] = (
        "created_by",
        "updated_by",
    )

    def save_model(
        self, request: HttpRequest, obj: Any, form: ModelForm, change: bool
    ) -> None:
        if not change and getattr(obj, "created_by_id", None) is None:
            obj.created_by = request.user
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


def _on_off(enabled: bool) -> tuple[str, str]:
    return (
        ("enabled", str(_("Enabled"))) if enabled else ("disabled", str(_("Disabled")))
    )


# --------------------------------------------------------------------------
