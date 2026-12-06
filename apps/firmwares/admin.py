"""Firmware catalogue, moderation and download administration.

Firmware records are only created and published through the moderation services in
``apps.firmwares.services``: the admin never adds typed firmware by hand and its
review fields are read-only, so approval/rejection/withdrawal always runs through
the same validated, audited code path as every other entry point.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from typing import Any, ClassVar

from django import forms
from django.contrib import messages
from django.contrib.admin import register
from django.contrib.admin.utils import unquote
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, QuerySet
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.template.response import SimpleTemplateResponse
from django.urls import URLPattern, path, reverse
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString
from django.utils.translation import gettext_lazy as _

from apps.core.admin_base import (
    BADGE_APPROVAL,
    BADGE_JOB,
    ImportExportMixin,
    ModelAdmin,
    NoAddModelAdmin,
    ReadOnlyModelAdmin,
    ReasonForm,
    TabularInline,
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
    DropdownFilter,
    RangeDateFilter,
    RangeDateTimeFilter,
    RelatedDropdownFilter,
)
from apps.core.admin_forms import (
    ActionForm,
    BaseDialogForm,
    ConsoleSelectWidget,
    ConsoleTextareaWidget,
    ConsoleTextInputWidget,
)
from apps.core.editor.admin import RichTextAdminMixin
from apps.core.permissions import user_has_perm
from apps.wallet.api import WalletError

from . import admin_access, admin_catalog_updates, admin_requests, admin_shortener
from .admin_access import AccessChangeAdmin
from .admin_io import (
    BrandResource,
    ChipsetResource,
    FlashingToolResource,
    GuideTemplateResource,
    ModelResource,
    OfficialFirmwareResource,
    ToolCategoryResource,
)
from .constants import MAIN_CATEGORIES
from .models import (
    AccessTier,
    AdGateLog,
    AutomatedBlogLink,
    Brand,
    ChangelogEntry,
    Chipset,
    ChipsetVendor,
    DeviceDriver,
    DownloadSession,
    DownloadToken,
    EngineeringFirmware,
    FirmwareDiff,
    FlashingGuideTemplate,
    FlashingTool,
    FlashingToolCategory,
    GeneratedFlashingGuide,
    HotlinkBlock,
    Model,
    ModifiedFirmware,
    OfficialFirmware,
    OtherFirmware,
    PendingFirmware,
    ReadbackFirmware,
    ReleaseNote,
    ServedDownload,
    TestResult,
    TrustedTester,
    UnclassifiedFirmware,
    Variant,
    VerificationCredit,
    VerificationReport,
    is_verified_file_size,
)
from .package_history import reset_free_allowance
from .references import type_key_for
from .services import (
    approve_pending_firmware,
    decide_verification_report,
    reject_pending_firmware,
    withdraw_firmware,
)
from .tool_categories import CategoryIndex
from .tracking_models import (
    FirmwareDownloadAttempt,
    FirmwareLinkReport,
    FirmwareStats,
    FirmwareView,
)

logger = logging.getLogger(__name__)

# Status values of the firmware workflows -> console badge colour.
BADGE_STATE: Mapping[str, str] = {
    **BADGE_APPROVAL,
    **BADGE_JOB,
    "active": "success",
    "used": "info",
    "expired": "warning",
    "revoked": "danger",
    "started": "info",
    "aborted": "warning",
    "submitted": "info",
    "published": "success",
    "pass": "success",
    "partial": "warning",
    "fail": "danger",
    "skip": "info",
    "open": "warning",
    "fulfilled": "success",
    "verified": "success",
    "unreviewed": "warning",
    "hidden": "danger",
    "complete": "success",
    "incomplete": "warning",
    "safe": "success",
    "moderate": "info",
    "advanced": "warning",
    "risky": "danger",
}

ReviewHandler = Callable[..., object]

# Concrete firmware category tables (each registered below with its own admin).
FIRMWARE_CATEGORY_MODELS = (
    OfficialFirmware,
    EngineeringFirmware,
    ReadbackFirmware,
    ModifiedFirmware,
    OtherFirmware,
    UnclassifiedFirmware,
)

# Access tier -> console badge colour.
EXPORT_ACTIONS = ("export_selected_csv", "export_selected_json")
BADGE_CATEGORY_KIND: Mapping[str, str] = {
    "general": "default",
    "chipset_vendor": "info",
    "chipset_family": "info",
    "brand": "success",
    "os_type": "warning",
}
BADGE_TIER: Mapping[str, str] = {
    "free": "success",
    "paid": "warning",
    "featured": "info",
}


def external_link(url: str) -> SafeString | str:
    """Read-only link to an external catalogue/download URL (no inline style)."""
    if not url:
        return "—"
    if not url.startswith(("https://", "http://")):
        return url
    return format_html(
        '<a href="{}" target="_blank" rel="noopener noreferrer nofollow">{}</a>',
        url,
        url,
    )


# ---------------------------------------------------------------------------
# Catalogue: chipsets, brands, models, variants
# ---------------------------------------------------------------------------


@register(ChipsetVendor)
class ChipsetVendorAdmin(ModelAdmin):
    list_display = ("name", "slug", "os_family", "default_flash_mode", "is_active")
    list_filter = ("os_family", "is_active")
    search_fields = ("name", "slug", "aliases")
    readonly_fields = ("created_at", "updated_at")


@register(Chipset)
class ChipsetAdmin(ImportExportMixin, ModelAdmin):
    import_export_resource = ChipsetResource
    actions = EXPORT_ACTIONS
    actions_list = ("import_data", "export_data")
    ordering = ("vendor__name", "name")
    list_select_related = ("vendor",)
    list_display = ("display_name", "vendor", "family", "slug", "model_count")
    list_filter = (
        ("vendor", ChoicesDropdownFilter),
        ("family", ChoicesDropdownFilter),
    )
    search_fields = ("name", "vendor__name", "family", "slug")
    readonly_fields = ("created_at", "updated_at")

    @display(description=_("Models"), ordering="models_total")
    def model_count(self, obj: Chipset) -> int:
        return int(getattr(obj, "models_total", 0))

    def get_queryset(self, request: HttpRequest) -> QuerySet[Chipset]:
        return super().get_queryset(request).annotate(models_total=Count("models"))


@register(AutomatedBlogLink)
class AutomatedBlogLinkAdmin(NoAddModelAdmin):
    list_display = ("kind", "brand", "model", "chipset", "post", "last_synced_at")
    list_filter = (
        ("kind", ChoicesDropdownFilter),
        ("last_synced_at", RangeDateTimeFilter),
    )
    list_select_related = ("brand", "model", "chipset__vendor", "post")
    raw_id_fields = ("brand", "model", "chipset", "post")
    readonly_fields = ("content_hash", "last_synced_at", "created_at", "updated_at")


class BrandModelInline(TabularInline):
    model = Model
    fields = ("name", "slug", "model_code", "status", "is_active")
    readonly_fields = ("name", "slug", "model_code", "status", "is_active")
    extra = 0
    template = "admin/edit_inline/brand_model_tabular.html"
    show_change_link = True
    can_delete = False
    tab = True
    ordering = ("name",)
    verbose_name_plural = _("Models")


@register(Brand)
class BrandAdmin(ImportExportMixin, ModelAdmin):
    import_export_resource = BrandResource
    actions = EXPORT_ACTIONS
    actions_list = ("import_data", "export_data")
    list_display = (
        "name",
        "slug",
        "model_count",
        "is_featured",
        "description_status",
        "created_at",
    )
    list_filter = ("is_featured", ("created_at", RangeDateTimeFilter))
    search_fields = ("name", "slug")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    readonly_fields = (
        "created_at",
        "updated_at",
        "website_link",
        "logo_link",
    )
    ordering = ("name",)
    inlines = (BrandModelInline,)
    fieldsets = (
        (
            _("Basic information"),
            {"fields": ("name", "slug", "is_featured"), "classes": ["tab"]},
        ),
        (
            _("Catalogue details"),
            {
                "fields": (
                    "description",
                    "website_url",
                    "website_link",
                    "logo_url",
                    "logo_upload",
                    "logo_link",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Link shortening"),
            {
                "fields": ("shortener_mode",),
                "classes": ["tab"],
                "description": _(
                    "How shared external download links of this brand are "
                    "shortened. A per-firmware override (Firmware shortener "
                    "overrides) beats this; Inherit follows Link shortener settings."
                ),
            },
        ),
        (
            _("Metadata"),
            {"fields": ("created_at", "updated_at"), "classes": ["tab"]},
        ),
    )

    @display(description=_("Models"), ordering="models_total")
    def model_count(self, obj: Brand) -> int:
        return int(getattr(obj, "models_total", 0))

    @display(
        description=_("Catalogue status"),
        label={"complete": "success", "incomplete": "warning"},
    )
    def description_status(self, obj: Brand) -> str:
        return "complete" if obj.description else "incomplete"

    @display(description=_("Website"))
    def website_link(self, obj: Brand) -> SafeString | str:
        return external_link(obj.website_url)

    @display(description=_("Logo URL"))
    def logo_link(self, obj: Brand) -> SafeString | str:
        return external_link(obj.logo_url)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Brand]:
        return super().get_queryset(request).annotate(models_total=Count("models"))


class VariantInline(TabularInline):
    model = Variant
    fields = ("name", "slug", "model_code", "region", "chipset", "is_active")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    show_change_link = True
    tab = True
    ordering = ("name",)
    verbose_name_plural = _("Variants")


@register(Model)
class DeviceModelAdmin(ImportExportMixin, ModelAdmin):
    import_export_resource = ModelResource
    actions = EXPORT_ACTIONS
    actions_list = ("import_data", "export_data")
    list_display = (
        "name",
        "brand",
        "model_code",
        "chipset_ref",
        "status",
        "variant_count",
        "created_at",
    )
    list_filter = (
        ("brand", RelatedDropdownFilter),
        ("status", ChoicesDropdownFilter),
        "is_active",
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = ("name", "slug", "brand__name", "model_code", "codename")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    readonly_fields = (
        "created_at",
        "updated_at",
        "image_link",
        "firmware_summary",
        "pending_uploads",
        "blog_post_link",
    )
    autocomplete_fields = ("brand", "chipset_ref")
    ordering = ("brand__name", "name")
    inlines = (VariantInline,)
    fieldsets = (
        (
            _("Identity"),
            {
                "fields": (
                    "brand",
                    "name",
                    "slug",
                    "marketing_name",
                    "codename",
                    "model_code",
                    "model_codes",
                    "also_known_as",
                    "description",
                    "status",
                    "is_active",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Hardware"),
            {
                "fields": (
                    "chipset",
                    "chipset_ref",
                    "cpu",
                    "gpu",
                    "network_technology",
                    "os_version",
                    "ram_options",
                    "storage_options",
                    "colors",
                    "display_size",
                    "battery",
                    "dimensions",
                    "weight",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Release"),
            {
                "fields": ("release_date", "announced_date", "regions"),
                "classes": ["tab"],
            },
        ),
        (
            _("Media"),
            {
                "fields": ("image_upload", "image_url", "image_link"),
                "classes": ["tab"],
            },
        ),
        (
            _("Related"),
            {
                "fields": ("firmware_summary", "pending_uploads", "blog_post_link"),
                "classes": ["tab"],
            },
        ),
        (
            _("Metadata"),
            {"fields": ("created_at", "updated_at"), "classes": ["tab"]},
        ),
    )

    @display(description=_("Variants"), ordering="variants_total")
    def variant_count(self, obj: Model) -> int:
        return int(getattr(obj, "variants_total", 0))

    @display(description=_("Firmware by category"))
    def firmware_summary(self, obj: Model) -> SafeString | str:
        if not obj.pk:
            return "—"
        rows = []
        for firmware_model in FIRMWARE_CATEGORY_MODELS:
            count = firmware_model.objects.filter(model=obj).count()
            if count:
                opts = firmware_model._meta
                url = reverse(f"admin:{opts.app_label}_{opts.model_name}_changelist")
                rows.append(
                    (f"{url}?model__id__exact={obj.pk}", opts.verbose_name, count)
                )
        if not rows:
            return str(_("No firmware yet."))
        return format_html_join(
            " · ",
            '<a href="{}">{}: {}</a>',
            rows,
        )

    @display(description=_("Pending uploads"))
    def pending_uploads(self, obj: Model) -> SafeString | str:
        if not obj.pk:
            return "—"
        count = PendingFirmware.objects.filter(
            uploaded_model=obj, admin_decision="pending"
        ).count()
        if not count:
            return str(_("Nothing waiting for review."))
        url = reverse("admin:firmwares_pendingfirmware_changelist")
        return format_html(
            '<a href="{}?uploaded_model__id__exact={}&admin_decision__exact=pending">'
            "{}</a>",
            url,
            obj.pk,
            _("%(count)s waiting for review") % {"count": count},
        )

    @display(description=_("Automated blog post"))
    def blog_post_link(self, obj: Model) -> SafeString | str:
        link = (
            AutomatedBlogLink.objects.select_related("post").filter(model=obj).first()
            if obj.pk
            else None
        )
        if link is None:
            return str(_("No automated blog post yet."))
        return format_html(
            '<a href="{}">{}</a>',
            reverse("admin:blog_post_change", args=[link.post_id]),
            link.post.title,
        )

    @display(description=_("Device photo URL"))
    def image_link(self, obj: Model) -> SafeString | str:
        return external_link(obj.image_url)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Model]:
        return (
            super()
            .get_queryset(request)
            .select_related("brand", "chipset_ref")
            .annotate(variants_total=Count("variants"))
        )


class VariantAdminForm(forms.ModelForm):
    """Brand first, then only that brand's models: the model must belong to it."""

    brand = forms.ModelChoiceField(
        queryset=Brand.objects.order_by("name"),
        label=_("Brand"),
        help_text=_("Choose the brand first; the model list shows only its models."),
        widget=ConsoleSelectWidget,
    )

    class Meta:
        model = Variant
        fields = (
            "brand",
            "model",
            "name",
            "slug",
            "model_code",
            "region",
            "carrier",
            "board_id",
            "chipset",
            "chipset_ref",
            "ram_options",
            "storage_options",
            "is_active",
        )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        brand_id = self._selected_brand_id()
        self.fields["brand"].widget.attrs.update(
            {
                "hx-get": reverse("admin:firmwares_variant_model_options"),
                "hx-trigger": "change",
                "hx-target": "#id_model",
                "hx-swap": "innerHTML",
            }
        )
        model_field = self.fields["model"]
        if isinstance(model_field, forms.ModelChoiceField):
            model_field.queryset = (
                Model.objects.filter(brand_id=brand_id).order_by("name")
                if brand_id
                else Model.objects.none()
            )
        if brand_id and "brand" not in self.initial:
            self.initial["brand"] = brand_id

    def _selected_brand_id(self) -> int | None:
        raw: object = self.data.get(self.add_prefix("brand")) if self.is_bound else None
        if raw in (None, ""):
            raw = (
                self.instance.model.brand_id
                if self.instance.model_id
                else self.initial.get("brand")
            )
        text = str(raw or "")
        return int(text) if text.isdigit() else None

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        brand, model = cleaned.get("brand"), cleaned.get("model")
        if brand and model and model.brand_id != brand.pk:
            self.add_error(
                "model", _("This model does not belong to the chosen brand.")
            )
        return cleaned


@register(Variant)
class VariantAdmin(ModelAdmin):
    form = VariantAdminForm
    list_display = (
        "name",
        "model",
        "brand_name",
        "model_code",
        "region",
        "chipset_ref",
        "is_active",
        "created_at",
    )
    list_filter = (
        ("model__brand", RelatedDropdownFilter),
        "is_active",
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = (
        "name",
        "slug",
        "model__name",
        "model__brand__name",
        "model_code",
        "region",
        "board_id",
    )
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    readonly_fields = ("created_at", "updated_at")
    autocomplete_fields = ("model", "chipset_ref")
    ordering = ("model__brand__name", "model__name", "name")
    fieldsets = (
        (
            _("Identification"),
            {
                "fields": (
                    "brand",
                    "model",
                    "name",
                    "slug",
                    "model_code",
                    "region",
                    "carrier",
                    "board_id",
                    "is_active",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Hardware"),
            {
                "fields": ("chipset", "chipset_ref", "ram_options", "storage_options"),
                "classes": ["tab"],
            },
        ),
        (
            _("Metadata"),
            {"fields": ("created_at", "updated_at"), "classes": ["tab"]},
        ),
    )

    @display(description=_("Brand"), ordering="model__brand__name")
    def brand_name(self, obj: Variant) -> str:
        return obj.model.brand.name

    def get_urls(self) -> list[URLPattern]:
        custom = path(
            "model-options/",
            self.admin_site.admin_view(self.model_options),
            name="firmwares_variant_model_options",
        )
        return [custom, *super().get_urls()]

    def model_options(self, request: HttpRequest) -> HttpResponse:
        """``<option>`` list of one brand's models for the dependent model select."""
        if not (
            self.has_add_permission(request) or self.has_change_permission(request)
        ):
            raise PermissionDenied
        raw = request.GET.get("brand", "")
        models = (
            Model.objects.filter(brand_id=int(raw)).order_by("name")
            if raw.isdigit()
            else Model.objects.none()
        )
        options = format_html_join(
            "", '<option value="{}">{}</option>', ((m.pk, m.name) for m in models)
        )
        return HttpResponse(
            format_html('<option value="">---------</option>{}', options)
        )

    def get_queryset(self, request: HttpRequest) -> QuerySet[Variant]:
        return (
            super().get_queryset(request).select_related("model__brand", "chipset_ref")
        )


# ---------------------------------------------------------------------------
# Catalogue creation requests: see ``admin_requests`` (registered on import)
# ---------------------------------------------------------------------------

REGISTERED_ADMIN_MODULES = (
    admin_catalog_updates,
    admin_requests,
    admin_access,
    admin_shortener,
)


# ---------------------------------------------------------------------------
# Firmware moderation
# ---------------------------------------------------------------------------


TIER_CHOICES = [("", _("As requested by the uploader")), *AccessTier.choices]


def _price_field(label: str) -> forms.DecimalField:
    return forms.DecimalField(
        label=label,
        required=False,
        min_value=0,
        max_digits=10,
        decimal_places=2,
        widget=ConsoleTextInputWidget,
    )


class FirmwareReviewActionForm(ActionForm):
    """Extra inputs for the bulk review actions on the changelist."""

    category = forms.ChoiceField(
        choices=[("", "— category (required to approve) —"), *MAIN_CATEGORIES],
        required=False,
        label="Firmware category",
        widget=ConsoleSelectWidget,
    )
    notes = forms.CharField(
        required=False,
        max_length=1000,
        label="Decision notes / rejection reason",
        widget=ConsoleTextareaWidget(attrs={"rows": 2}),
    )


class ApproveUploadForm(BaseDialogForm):
    category = forms.ChoiceField(
        choices=MAIN_CATEGORIES,
        label=_("Firmware category"),
        widget=ConsoleSelectWidget,
    )
    access_tier = forms.ChoiceField(
        choices=TIER_CHOICES,
        required=False,
        label=_("Access tier"),
        help_text=_("Only files from approved sellers can be paid or featured."),
        widget=ConsoleSelectWidget,
    )
    approved_price = _price_field(str(_("Approved price (USD, paid files only)")))
    notes = forms.CharField(
        required=False,
        max_length=1000,
        label=_("Decision notes"),
        widget=ConsoleTextareaWidget(attrs={"rows": 3}),
    )

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        tier, price = cleaned.get("access_tier"), cleaned.get("approved_price")
        if tier == AccessTier.PAID and not price:
            self.add_error("approved_price", _("A paid file needs an approved price."))
        if tier in (AccessTier.FREE, AccessTier.FEATURED) and price:
            self.add_error("approved_price", _("Only paid files have a price."))
        return cleaned


@register(PendingFirmware)
class PendingFirmwareAdmin(NoAddModelAdmin):
    action_form = FirmwareReviewActionForm
    actions = ("approve_selected", "reject_selected", "withdraw_selected")
    actions_list = ("submit_firmware",)
    actions_row = ("approve_upload", "reject_upload", "withdraw_upload")
    actions_detail = ("approve_upload", "reject_upload", "withdraw_upload")
    list_display = (
        "original_file_name",
        "source_type",
        "uploader",
        "decision_badge",
        "uploaded_brand",
        "uploaded_model",
        "package_format",
        "tier_badge",
        "reviewed_by",
        "created_at",
    )
    list_filter = (
        ("admin_decision", ChoicesDropdownFilter),
        ("access_tier", ChoicesDropdownFilter),
        ("source_type", ChoicesDropdownFilter),
        ("package_format", ChoicesDropdownFilter),
        "is_password_protected",
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = (
        "original_file_name",
        "uploaded_brand__name",
        "uploaded_model__name",
        "chipset",
    )
    readonly_fields = (
        "created_at",
        "updated_at",
        "id",
        "source_type",
        "stored_file_path",
        "external_url",
        "external_link",
        "file_size",
        "file_hash",
        "admin_decision",
        "admin_notes",
        "category_locked",
        "reviewed_by",
        "reviewed_at",
        "routed_category",
        "routed_object_id",
        "access_tier",
        "proposed_price",
        "approved_price",
        "price_reviewed_by",
        "price_reviewed_at",
    )
    autocomplete_fields = ("uploaded_brand", "uploaded_model", "uploaded_variant")
    list_select_related = ("uploader", "reviewed_by")
    raw_id_fields = ("uploader",)
    fieldsets = (
        (
            _("File"),
            {
                "fields": (
                    "id",
                    "original_file_name",
                    "source_type",
                    "stored_file_path",
                    "external_url",
                    "external_link",
                    "file_size",
                    "file_hash",
                    "uploader",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Classification"),
            {
                "fields": (
                    "uploaded_brand",
                    "uploaded_model",
                    "uploaded_variant",
                    "package_format",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Access and price"),
            {
                "fields": (
                    "access_tier",
                    "proposed_price",
                    "approved_price",
                    "price_reviewed_by",
                    "price_reviewed_at",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Review"),
            {
                "fields": (
                    "admin_decision",
                    "admin_notes",
                    "category_locked",
                    "reviewed_by",
                    "reviewed_at",
                    "routed_category",
                    "routed_object_id",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Technical"),
            {
                "fields": (
                    "chipset",
                    "metadata",
                    "is_password_protected",
                    "encrypted_password",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Timestamps"),
            {"fields": ("created_at", "updated_at"), "classes": ["tab"]},
        ),
    )

    @action(
        description=_("Submit firmware for review"),
        icon="upload",
        permissions=["view"],
    )
    def submit_firmware(self, request: HttpRequest) -> HttpResponse:
        """Use the verified member intake flow instead of bypassing moderation."""
        return HttpResponseRedirect(reverse("firmwares:contribute"))

    def get_readonly_fields(
        self, request: HttpRequest, obj: PendingFirmware | None = None
    ) -> tuple[str, ...]:
        """Lock a verified size; a missing or invalid one must stay correctable.

        ``PendingFirmware.clean`` reports a bad size on the ``file_size`` field, so
        the field has to be on the form or saving the submission would crash.
        """
        fields = tuple(super().get_readonly_fields(request, obj))
        if obj is not None and not is_verified_file_size(obj.file_size):
            return tuple(field for field in fields if field != "file_size")
        return fields

    @display(description=_("Decision"), ordering="admin_decision", label=BADGE_STATE)
    def decision_badge(self, obj: PendingFirmware) -> str:
        return obj.admin_decision

    @display(description=_("Tier"), ordering="access_tier", label=BADGE_TIER)
    def tier_badge(self, obj: PendingFirmware) -> str:
        return obj.access_tier

    @display(description=_("External download"))
    def external_link(self, obj: PendingFirmware) -> SafeString | str:
        return external_link(obj.external_url)

    def _review(
        self,
        request: HttpRequest,
        queryset: QuerySet[PendingFirmware],
        handler: ReviewHandler,
        done_label: str,
        **kwargs: Any,
    ) -> None:
        done = 0
        problems: list[str] = []
        for pending in queryset:
            try:
                handler(pending, request.user, **kwargs)
            except (PermissionDenied, ValidationError) as exc:
                detail = " ".join(getattr(exc, "messages", [str(exc)]))
                problems.append(f"{pending.original_file_name}: {detail}")
            else:
                done += 1
        if done:
            self.message_user(request, f"{done_label} {done} upload(s).")
        for problem in problems:
            self.message_user(request, problem, level=messages.ERROR)

    def _review_one(
        self,
        request: HttpRequest,
        object_id: str,
        handler: ReviewHandler,
        done_label: str,
        **kwargs: Any,
    ) -> HttpResponse:
        pending = self.get_object(request, unquote(object_id))
        if pending is None:
            raise Http404
        self._review(
            request,
            PendingFirmware.objects.filter(pk=pending.pk),
            handler,
            done_label,
            **kwargs,
        )
        return htmx_redirect(return_url(request, change_url(self, pending.pk)))

    @action(
        description="Approve selected uploads (choose a category)",
        permissions=["change"],
    )
    def approve_selected(
        self, request: HttpRequest, queryset: QuerySet[PendingFirmware]
    ) -> None:
        category = request.POST.get("category", "")
        if not category:
            self.message_user(
                request,
                "Choose a firmware category before approving.",
                level=messages.ERROR,
            )
            return
        self._review(
            request,
            queryset,
            approve_pending_firmware,
            "Approved",
            category=category,
            notes=request.POST.get("notes", ""),
        )

    @action(
        description="Reject selected uploads (reason required)", permissions=["change"]
    )
    def reject_selected(
        self, request: HttpRequest, queryset: QuerySet[PendingFirmware]
    ) -> None:
        self._review(
            request,
            queryset,
            reject_pending_firmware,
            "Rejected",
            notes=request.POST.get("notes", ""),
        )

    @action(
        description="Withdraw approved uploads back to pending (reason required)",
        permissions=["change"],
    )
    def withdraw_selected(
        self, request: HttpRequest, queryset: QuerySet[PendingFirmware]
    ) -> None:
        self._review(
            request,
            queryset,
            withdraw_firmware,
            "Withdrew",
            reason=request.POST.get("notes", ""),
        )

    @action(
        description=_("Approve"),
        icon="check_circle",
        permissions=["change"],
        url_path="approve-upload",
        dialog=confirm_dialog(
            _("Approve this upload"),
            _("Routes the file into the chosen category and publishes it."),
            ApproveUploadForm,
            submit=_("Approve"),
        ),
    )
    def approve_upload(
        self, request: HttpRequest, form: BaseDialogForm, object_id: str
    ) -> HttpResponse:
        return self._review_one(
            request,
            object_id,
            approve_pending_firmware,
            "Approved",
            category=str(form.cleaned_data["category"]),
            notes=str(form.cleaned_data["notes"]),
            access_tier=str(form.cleaned_data["access_tier"]) or None,
            approved_price=form.cleaned_data["approved_price"],
        )

    @action(
        description=_("Reject"),
        icon="block",
        permissions=["change"],
        url_path="reject-upload",
        dialog=confirm_dialog(
            _("Reject this upload"),
            _("The reason is stored and sent to the uploader."),
            ReasonForm,
            submit=_("Reject"),
        ),
    )
    def reject_upload(
        self, request: HttpRequest, form: BaseDialogForm, object_id: str
    ) -> HttpResponse:
        return self._review_one(
            request,
            object_id,
            reject_pending_firmware,
            "Rejected",
            notes=str(form.cleaned_data["reason"]),
        )

    @action(
        description=_("Withdraw"),
        icon="undo",
        permissions=["change"],
        url_path="withdraw-upload",
        dialog=confirm_dialog(
            _("Withdraw this approved upload"),
            _("Unpublishes the firmware and returns the upload to pending review."),
            ReasonForm,
            submit=_("Withdraw"),
        ),
    )
    def withdraw_upload(
        self, request: HttpRequest, form: BaseDialogForm, object_id: str
    ) -> HttpResponse:
        return self._review_one(
            request,
            object_id,
            withdraw_firmware,
            "Withdrew",
            reason=str(form.cleaned_data["reason"]),
        )


BASE_FIRMWARE_ACTIONS: tuple[str, ...] = (
    "activate_selected",
    "deactivate_selected",
    "change_access_selected",
)


class BaseFirmwareAdmin(AccessChangeAdmin):
    """Typed firmware records are created only by approving a pending upload."""

    actions = BASE_FIRMWARE_ACTIONS
    list_display = (
        "original_file_name",
        "brand",
        "model",
        "variant",
        "chipset",
        "source_type",
        "file_size",
        "review_state",
        "tier_badge",
        "is_active",
        "download_count",
        "view_count",
        "created_at",
        "updated_at",
    )
    list_filter = (
        ("brand", RelatedDropdownFilter),
        ("access_tier", ChoicesDropdownFilter),
        ("source_type", ChoicesDropdownFilter),
        ("package_format", ChoicesDropdownFilter),
        "is_verified",
        "is_active",
        "is_password_protected",
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = (
        "original_file_name",
        "brand__name",
        "model__name",
        "variant__name",
        "chipset",
    )
    readonly_fields = (
        "created_at",
        "updated_at",
        "id",
        "source_type",
        "stored_file_path",
        "external_url",
        "external_link",
        "file_hash",
        "is_verified",
        "reviewed_by",
        "reviewed_at",
        "uploader",
        "encrypted_password",
        "download_count",
        "view_count",
        "proposed_price",
        "access_tier",
        "approved_price",
        "access_history",
        "price_reviewed_by",
        "price_reviewed_at",
    )
    autocomplete_fields = ("brand", "model", "variant")
    fieldsets = (
        (
            _("Source"),
            {
                "fields": (
                    "id",
                    "original_file_name",
                    "source_type",
                    "stored_file_path",
                    "external_url",
                    "external_link",
                    "file_size",
                    "file_hash",
                    "uploader",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Device and build"),
            {
                "fields": (
                    "brand",
                    "model",
                    "variant",
                    "chipset",
                    "package_format",
                    "android_version",
                    "security_patch",
                    "build_date",
                    "build_number",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Review and availability"),
            {
                "fields": ("is_verified", "reviewed_by", "reviewed_at", "is_active"),
                "classes": ["tab"],
            },
        ),
        (
            _("Access and price"),
            {
                "fields": (
                    "access_tier",
                    "proposed_price",
                    "approved_price",
                    "price_reviewed_by",
                    "price_reviewed_at",
                    "access_history",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Technical"),
            {
                "fields": (
                    "partitions",
                    "metadata",
                    "is_password_protected",
                    "encrypted_password",
                    "download_count",
                    "view_count",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Timestamps"),
            {"fields": ("created_at", "updated_at"), "classes": ["tab"]},
        ),
    )

    @display(description=_("Review"), ordering="is_verified", label=BADGE_STATE)
    def review_state(self, obj: Any) -> str:
        return "verified" if obj.is_verified else "unreviewed"

    @display(description=_("Tier"), ordering="access_tier", label=BADGE_TIER)
    def tier_badge(self, obj: Any) -> str:
        return str(obj.access_tier)

    @display(description=_("External download"))
    def external_link(self, obj: Any) -> SafeString | str:
        return external_link(obj.external_url)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        return (
            super()
            .get_queryset(request)
            .select_related("brand", "model", "variant", "uploader")
        )

    def _set_active(
        self, request: HttpRequest, queryset: QuerySet[Any], active: bool, label: str
    ) -> None:
        count = 0
        for firmware in queryset:
            firmware.is_active = active
            firmware.save(update_fields=["is_active", "updated_at"])
            count += 1
        self.message_user(request, f"{label} {count} firmware records.")

    @action(description="Make selected firmware available", permissions=["change"])
    def activate_selected(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        self._set_active(request, queryset, True, "Activated")

    @action(description="Hide selected firmware from downloads", permissions=["change"])
    def deactivate_selected(
        self, request: HttpRequest, queryset: QuerySet[Any]
    ) -> None:
        self._set_active(request, queryset, False, "Deactivated")


@register(OfficialFirmware)
class OfficialFirmwareAdmin(ImportExportMixin, BaseFirmwareAdmin):
    """Imported firmware rows are submitted for review, never published verified."""

    import_export_resource = OfficialFirmwareResource
    actions = (*BASE_FIRMWARE_ACTIONS, *EXPORT_ACTIONS)
    actions_list = ("import_data", "export_data")

    def has_import_data_permission(self, request: HttpRequest) -> bool:
        return bool(user_has_perm(request.user, "firmwares.add_pendingfirmware"))


@register(EngineeringFirmware)
class EngineeringFirmwareAdmin(BaseFirmwareAdmin):
    pass


@register(ReadbackFirmware)
class ReadbackFirmwareAdmin(BaseFirmwareAdmin):
    pass


@register(ModifiedFirmware)
class ModifiedFirmwareAdmin(BaseFirmwareAdmin):
    pass


@register(OtherFirmware)
class OtherFirmwareAdmin(BaseFirmwareAdmin):
    pass


@register(UnclassifiedFirmware)
class UnclassifiedFirmwareAdmin(BaseFirmwareAdmin):
    pass


# ---------------------------------------------------------------------------
# Changelog
# ---------------------------------------------------------------------------


class ReleaseNoteInline(TabularInline):
    model = ReleaseNote
    extra = 1
    tab = True
    ordering = ("id",)


@register(ChangelogEntry)
class ChangelogEntryAdmin(ModelAdmin):
    list_display = ("version", "title", "release_date", "is_published")
    list_filter = ("is_published", ("release_date", RangeDateFilter))
    search_fields = ("version", "title")
    inlines = (ReleaseNoteInline,)


@register(FirmwareDiff)
class FirmwareDiffAdmin(ModelAdmin):
    list_display = ("old_firmware", "new_firmware", "generated_at")
    readonly_fields = ("generated_at",)
    raw_id_fields = ("old_firmware", "new_firmware")


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


@register(TrustedTester)
class TrustedTesterAdmin(ModelAdmin):
    list_display = ("user", "fw_count", "avg_rating", "is_active", "approved_at")
    list_filter = ("is_active", ("approved_at", RangeDateTimeFilter))
    search_fields = ("user__email", "user__username")
    raw_id_fields = ("user",)
    readonly_fields = ("approved_at",)


class TestResultInline(TabularInline):
    model = TestResult
    extra = 0
    tab = True
    ordering = ("id",)


@register(VerificationReport)
class VerificationReportAdmin(ModelAdmin):
    actions_row = ("publish_report", "reject_report")
    actions_detail = ("publish_report", "reject_report")
    list_display = (
        "pk",
        "target_label",
        "contributor",
        "firmware",
        "tester",
        "verdict_badge",
        "status_badge",
        "created_at",
    )
    list_filter = (
        ("verdict", ChoicesDropdownFilter),
        ("status", ChoicesDropdownFilter),
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = (
        "contributor__email",
        "tester__user__email",
        "firmware__original_file_name",
    )
    readonly_fields = (
        "created_at",
        "updated_at",
        "firmware",
        "content_type",
        "object_id",
        "device",
        "tester",
        "contributor",
        "verdict",
        "test_details",
        "status",
        "reviewed_by",
        "reviewed_at",
        "review_notes",
    )
    inlines = (TestResultInline,)

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    @display(description=_("Firmware"))
    def target_label(self, obj: VerificationReport) -> str:
        return str(obj.firmware_target or obj.firmware or "Unavailable firmware")

    def _decide_report(
        self, request: HttpRequest, object_id: str, decision: str, notes: str
    ) -> HttpResponse:
        try:
            report = decide_verification_report(
                object_id, request.user, decision=decision, notes=notes
            )
        except (PermissionDenied, ValidationError, WalletError) as error:
            self.message_user(request, str(error), level=messages.ERROR)
        else:
            label = (
                "Published"
                if decision == VerificationReport.Status.PUBLISHED
                else "Rejected"
            )
            self.message_user(
                request,
                _("%(decision)s firmware test report %(report)s.")
                % {"decision": label, "report": report.pk},
                level=messages.SUCCESS,
            )
        return htmx_redirect(
            return_url(
                request, reverse("admin:firmwares_verificationreport_changelist")
            )
        )

    @action(
        description=_("Publish report"),
        icon="check_circle",
        permissions=["change"],
        url_path="publish-report",
        dialog=confirm_dialog(
            _("Publish this test report"),
            _("The report becomes public and eligible for one-time member rewards."),
            BaseDialogForm,
            submit=_("Publish"),
        ),
    )
    def publish_report(
        self, request: HttpRequest, form: BaseDialogForm, object_id: str
    ) -> HttpResponse:
        del form
        return self._decide_report(
            request, object_id, VerificationReport.Status.PUBLISHED, ""
        )

    @action(
        description=_("Reject report"),
        icon="block",
        permissions=["change"],
        url_path="reject-report",
        dialog=confirm_dialog(
            _("Reject this test report"),
            _("A reason is required and is stored with the staff decision."),
            ReasonForm,
            submit=_("Reject"),
        ),
    )
    def reject_report(
        self, request: HttpRequest, form: BaseDialogForm, object_id: str
    ) -> HttpResponse:
        return self._decide_report(
            request,
            object_id,
            VerificationReport.Status.REJECTED,
            str(form.cleaned_data["reason"]),
        )

    @display(description=_("Verdict"), ordering="verdict", label=BADGE_STATE)
    def verdict_badge(self, obj: VerificationReport) -> str:
        return obj.verdict

    @display(description=_("Status"), ordering="status", label=BADGE_STATE)
    def status_badge(self, obj: VerificationReport) -> str:
        return obj.status


@register(TestResult)
class TestResultAdmin(ModelAdmin):
    list_display = ("report", "test_name", "result_badge")
    list_filter = (("result", ChoicesDropdownFilter),)
    search_fields = ("test_name",)
    raw_id_fields = ("report",)

    @display(description=_("Result"), ordering="result", label=BADGE_STATE)
    def result_badge(self, obj: TestResult) -> str:
        return obj.result


@register(VerificationCredit)
class VerificationCreditAdmin(ModelAdmin):
    list_display = ("user", "firmware", "credits_earned", "created_at")
    list_filter = (("created_at", RangeDateTimeFilter),)
    readonly_fields = ("created_at",)
    autocomplete_fields = ("firmware",)
    raw_id_fields = ("user", "report")


# ---------------------------------------------------------------------------
# Download links
# ---------------------------------------------------------------------------


@register(DownloadToken)
class DownloadTokenAdmin(NoAddModelAdmin):
    list_display = (
        "token_short",
        "firmware_target",
        "user",
        "status_badge",
        "ad_gate_completed",
        "expires_at",
    )
    list_filter = (
        ("status", ChoicesDropdownFilter),
        "ad_gate_required",
        ("expires_at", RangeDateTimeFilter),
    )
    search_fields = ("user__email",)
    # Explicit on purpose: ``firmware`` is a generic foreign key, and Django 6.1 would
    # otherwise try to ``select_related`` it from ``list_display`` and fail.
    list_select_related = ("user",)
    exclude = ("token",)
    readonly_fields = (
        "content_type",
        "object_id",
        "user",
        "anon_hash",
        "ad_gate_required",
        "ad_gate_completed",
        "ip",
        "status",
        "expires_at",
        "created_at",
        "used_at",
    )
    actions = ("revoke_selected",)

    def get_queryset(self, request: HttpRequest) -> QuerySet[DownloadToken]:
        """Resolve the generic firmware targets of a page in one query per type."""
        queryset = super().get_queryset(request).select_related("content_type")
        content_type_ids = queryset.values_list("content_type_id", flat=True).distinct()
        content_types = ContentType.objects.filter(pk__in=content_type_ids)
        if any(content_type.model_class() is None for content_type in content_types):
            return queryset
        return queryset.prefetch_related("firmware")

    @display(description=_("Token"))
    def token_short(self, obj: DownloadToken) -> str:
        return f"{obj.token[:12]}…"

    @display(description=_("Firmware"))
    def firmware_target(self, obj: DownloadToken) -> str:
        content_type = obj.content_type
        if content_type is None or content_type.model_class() is None:
            return "-"
        target = obj.firmware
        return str(target) if target is not None else "-"

    @display(description=_("Status"), ordering="status", label=BADGE_STATE)
    def status_badge(self, obj: DownloadToken) -> str:
        return obj.status

    @action(description=_("Revoke selected active tokens"), permissions=["change"])
    def revoke_selected(
        self, request: HttpRequest, queryset: QuerySet[DownloadToken]
    ) -> None:
        count = queryset.filter(status=DownloadToken.Status.ACTIVE).update(
            status=DownloadToken.Status.REVOKED
        )
        self.message_user(request, _("%(count)d token(s) revoked.") % {"count": count})


@register(DownloadSession)
class DownloadSessionAdmin(ReadOnlyModelAdmin):
    list_display = (
        "pk",
        "token",
        "user",
        "status_badge",
        "bytes_delivered",
        "redeem_count",
        "lease_expires_at",
        "released_at",
        "started_at",
    )
    list_filter = (
        ("status", ChoicesDropdownFilter),
        ("started_at", RangeDateTimeFilter),
    )
    raw_id_fields = ("token", "user")

    @display(description=_("Status"), ordering="status", label=BADGE_STATE)
    def status_badge(self, obj: DownloadSession) -> str:
        return obj.status


@register(AdGateLog)
class AdGateLogAdmin(ReadOnlyModelAdmin):
    list_display = (
        "token",
        "session",
        "ad_type",
        "proof",
        "watched_seconds",
        "completed",
        "credits_earned",
    )
    list_filter = (
        ("ad_type", ChoicesDropdownFilter),
        ("proof", ChoicesDropdownFilter),
        "completed",
        ("created_at", RangeDateTimeFilter),
    )
    raw_id_fields = ("token", "session")


@register(HotlinkBlock)
class HotlinkBlockAdmin(ModelAdmin):
    list_display = ("domain", "is_active", "blocked_count", "created_at")
    list_filter = ("is_active",)
    search_fields = ("domain",)
    readonly_fields = ("blocked_count", "created_at", "updated_at")


# ---------------------------------------------------------------------------
# Flashing tools and guides
# ---------------------------------------------------------------------------


_category_index: ContextVar[CategoryIndex | None] = ContextVar(
    "tool_category_index", default=None
)


class CategoryEmptyFilter(DropdownFilter):
    """Categories without any active tool or published guide (``empty``) or with some."""

    title = _("Content")
    parameter_name = "content"

    def lookups(self, request: HttpRequest, model_admin: Any) -> list[tuple[str, str]]:
        return [("empty", "Empty"), ("used", "Has tools or guides")]

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[FlashingToolCategory]
    ) -> QuerySet[FlashingToolCategory]:
        value = self.value()
        if value not in {"empty", "used"}:
            return queryset
        index = CategoryIndex.build()
        empty = [cat.pk for cat in index.categories if index.is_empty(cat)]
        return (
            queryset.filter(pk__in=empty)
            if value == "empty"
            else queryset.exclude(pk__in=empty)
        )


@register(FlashingToolCategory)
class FlashingToolCategoryAdmin(ImportExportMixin, ModelAdmin):
    """Staff view of every category with its kind, parent and content counts.

    Generated categories (``is_auto``) are kept in sync by
    ``apps.firmwares.tool_categories``; their source fields are read-only here.
    Empty categories are flagged: they are never listed publicly.
    """

    import_export_resource = ToolCategoryResource
    actions = EXPORT_ACTIONS
    actions_list = ("import_data", "export_data")
    list_display = (
        "name",
        "kind_badge",
        "parent",
        "auto_badge",
        "tool_total",
        "guide_total",
        "empty_flag",
        "sort_order",
        "is_active",
    )
    list_filter = (
        ("kind", ChoicesDropdownFilter),
        ("parent", RelatedDropdownFilter),
        ("is_auto", BooleanRadioFilter),
        "is_active",
        CategoryEmptyFilter,
    )
    search_fields = ("name", "slug", "vendor", "family", "brand__name")
    list_select_related = ("parent", "brand")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    autocomplete_fields = ("parent", "brand")

    def get_readonly_fields(
        self, request: HttpRequest, obj: FlashingToolCategory | None = None
    ) -> tuple[str, ...]:
        locked = ("is_auto", "slug_history")
        if obj is not None and obj.is_auto:
            return (*locked, "kind", "parent", "vendor", "family", "brand", "os_key")
        return locked

    def get_form(
        self,
        request: HttpRequest,
        obj: FlashingToolCategory | None = None,
        change: bool = False,
        **kwargs: Any,
    ) -> Any:
        """A hand-made category needs no kind: it stays a ``general`` category."""
        form = super().get_form(request, obj, change=change, **kwargs)
        kind = form.base_fields.get("kind")
        if kind is not None:
            kind.required = False
        return form

    def changelist_view(
        self, request: HttpRequest, extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        token = _category_index.set(CategoryIndex.build())
        try:
            response = super().changelist_view(request, extra_context)
            if isinstance(response, SimpleTemplateResponse):
                response.render()  # display callables read the index while set
            return response
        finally:
            _category_index.reset(token)

    def _counts(self, obj: FlashingToolCategory) -> tuple[int, int]:
        index = _category_index.get()
        return index.counts(obj) if index is not None else (0, 0)

    @display(description=_("Kind"), ordering="kind", label=BADGE_CATEGORY_KIND)
    def kind_badge(self, obj: FlashingToolCategory) -> tuple[str, str]:
        return str(obj.kind), str(obj.get_kind_display())

    @display(description=_("Source"), label={"auto": "info", "manual": "default"})
    def auto_badge(self, obj: FlashingToolCategory) -> str:
        return "auto" if obj.is_auto else "manual"

    @display(description=_("Tools"))
    def tool_total(self, obj: FlashingToolCategory) -> int:
        return self._counts(obj)[0]

    @display(description=_("Guides"))
    def guide_total(self, obj: FlashingToolCategory) -> int:
        return self._counts(obj)[1]

    @display(
        description=_("Public"),
        label={"empty": "warning", "hidden": "default", "listed": "success"},
    )
    def empty_flag(self, obj: FlashingToolCategory) -> str:
        index = _category_index.get()
        if index is None or index.is_listed(obj):
            return "listed"
        return "empty" if index.is_empty(obj) else "hidden"


@register(FlashingTool)
class FlashingToolAdmin(ImportExportMixin, RichTextAdminMixin, ModelAdmin):
    import_export_resource = FlashingToolResource
    actions = EXPORT_ACTIONS
    actions_list = ("import_data", "export_data")
    rich_text_fields: ClassVar[Mapping[str, str]] = {"instructions": "firmware_notes"}
    list_display = (
        "name",
        "category",
        "tool_type",
        "platform",
        "risk_badge",
        "is_active",
        "is_featured",
    )
    list_filter = (
        ("category", RelatedDropdownFilter),
        ("tool_type", ChoicesDropdownFilter),
        ("platform", ChoicesDropdownFilter),
        ("risk_level", ChoicesDropdownFilter),
        "is_active",
        "is_featured",
    )
    search_fields = ("name", "slug")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    filter_horizontal = ("supported_brands", "chipsets")
    readonly_fields = (
        "created_at",
        "updated_at",
        "views_count",
        "downloads_count",
        "download_link",
        "official_link",
    )
    fieldsets = (
        (
            _("Overview"),
            {
                "fields": (
                    "name",
                    "slug",
                    "category",
                    "tool_type",
                    "platform",
                    "risk_level",
                    "description",
                    "hero_image",
                    "is_active",
                    "is_featured",
                    "is_free",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Links and version"),
            {
                "fields": (
                    "download_url",
                    "download_link",
                    "official_url",
                    "official_link",
                    "version",
                    "last_version_date",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Compatibility"),
            {
                "fields": (
                    "supported_brands",
                    "chipsets",
                    "features",
                    "requirements",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Instructions"),
            {"fields": ("instructions",), "classes": ["tab"]},
        ),
        (
            _("Statistics"),
            {
                "fields": (
                    "views_count",
                    "downloads_count",
                    "created_at",
                    "updated_at",
                ),
                "classes": ["tab"],
            },
        ),
    )

    @display(description=_("Risk"), ordering="risk_level", label=BADGE_STATE)
    def risk_badge(self, obj: FlashingTool) -> str:
        return obj.risk_level

    @display(description=_("Download URL"))
    def download_link(self, obj: FlashingTool) -> SafeString | str:
        return external_link(obj.download_url)

    @display(description=_("Official site"))
    def official_link(self, obj: FlashingTool) -> SafeString | str:
        return external_link(obj.official_url)

    def get_queryset(self, request: HttpRequest) -> QuerySet[FlashingTool]:
        return super().get_queryset(request).select_related("category")


@register(DeviceDriver)
class DeviceDriverAdmin(ModelAdmin):
    list_display = (
        "name",
        "provider_name",
        "source_type",
        "brand",
        "chipset",
        "platform",
        "is_active",
        "last_verified_on",
    )
    list_filter = ("source_type", "platform", "is_active")
    search_fields = (
        "name",
        "slug",
        "provider_name",
        "brand__name",
        "chipset__name",
        "chipset__vendor__name",
    )
    autocomplete_fields = ("brand", "chipset")
    readonly_fields = ("created_at", "updated_at")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    fieldsets = (
        (
            _("Driver source"),
            {
                "fields": (
                    "name",
                    "slug",
                    "provider_name",
                    "source_type",
                    "platform",
                    "version",
                    "description",
                    "source_url",
                    "last_verified_on",
                    "is_active",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Compatibility scope"),
            {
                "fields": ("brand", "chipset"),
                "description": _(
                    "Choose a brand, a chipset, or both. Model matches are derived "
                    "from the device catalog; verify exact model and operating-system "
                    "support before publishing."
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Record history"),
            {"fields": ("created_at", "updated_at"), "classes": ["tab"]},
        ),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[DeviceDriver]:
        return super().get_queryset(request).select_related("brand", "chipset__vendor")


@register(FlashingGuideTemplate)
class FlashingGuideTemplateAdmin(ImportExportMixin, ModelAdmin):
    import_export_resource = GuideTemplateResource
    actions = EXPORT_ACTIONS
    actions_list = ("import_data", "export_data")
    list_display = (
        "title_template",
        "guide_type",
        "brand",
        "auto_generate",
        "submit_for_review",
        "is_active",
        "generated_count",
    )
    list_filter = (
        ("guide_type", ChoicesDropdownFilter),
        ("brand", RelatedDropdownFilter),
        "auto_generate",
        "submit_for_review",
        "is_active",
    )
    search_fields = ("title_template",)
    readonly_fields = ("generated_count", "created_at", "updated_at")
    autocomplete_fields = ("brand",)
    filter_horizontal = ("recommended_tools",)


@register(GeneratedFlashingGuide)
class GeneratedFlashingGuideAdmin(ReadOnlyModelAdmin):
    list_display = ("template", "brand", "model", "created_at")
    list_filter = (
        ("brand", RelatedDropdownFilter),
        ("created_at", RangeDateTimeFilter),
    )
    raw_id_fields = ("template", "post", "brand", "model")


# ---------------------------------------------------------------------------
# Tracking
# ---------------------------------------------------------------------------


@register(FirmwareView)
class FirmwareViewAdmin(ReadOnlyModelAdmin):
    list_display = ("content_type", "object_id", "user", "viewed_at")
    list_filter = (
        ("content_type", RelatedDropdownFilter),
        ("viewed_at", RangeDateTimeFilter),
    )
    raw_id_fields = ("user",)


@register(FirmwareDownloadAttempt)
class FirmwareDownloadAttemptAdmin(ReadOnlyModelAdmin):
    list_display = ("content_type", "object_id", "user", "status_badge", "initiated_at")
    list_filter = (
        ("status", ChoicesDropdownFilter),
        ("initiated_at", RangeDateTimeFilter),
    )
    raw_id_fields = ("user",)

    @display(description=_("Status"), ordering="status", label=BADGE_STATE)
    def status_badge(self, obj: FirmwareDownloadAttempt) -> str:
        return obj.status


@register(FirmwareLinkReport)
class FirmwareLinkReportAdmin(NoAddModelAdmin):
    list_display = (
        "id",
        "reason",
        "status",
        "firmware_page",
        "content_type",
        "object_id",
        "reporter",
        "created_at",
    )
    list_filter = (
        ("status", ChoicesDropdownFilter),
        ("reason", ChoicesDropdownFilter),
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = (
        "firmware_name",
        "reporter__email",
        "reporter__username",
        "details",
    )
    readonly_fields = (
        "content_type",
        "object_id",
        "reporter",
        "reason",
        "firmware_name",
        "firmware_page",
        "details",
        "created_at",
        "updated_at",
    )
    fields = (
        "content_type",
        "object_id",
        "reporter",
        "reason",
        "firmware_name",
        "firmware_page",
        "details",
        "status",
        "staff_notes",
        "created_at",
        "updated_at",
    )
    date_hierarchy = "created_at"

    def get_queryset(self, request: HttpRequest) -> QuerySet[FirmwareLinkReport]:
        queryset = super().get_queryset(request).select_related("content_type")
        content_type_ids = queryset.values_list("content_type_id", flat=True).distinct()
        content_types = ContentType.objects.filter(pk__in=content_type_ids)
        if any(content_type.model_class() is None for content_type in content_types):
            return queryset
        return queryset.prefetch_related("firmware")

    @display(description=_("Firmware"))
    def firmware_page(self, obj: FirmwareLinkReport) -> str:
        """Render the linked firmware or its preserved report name."""
        if obj.content_type is None or obj.content_type.model_class() is None:
            return f"{obj.firmware_name} (record removed)"
        firmware = obj.firmware
        if firmware is None:
            return f"{obj.firmware_name} (record removed)"
        href = reverse(
            "firmwares:firmware_detail",
            kwargs={
                "firmware_type": type_key_for(firmware),
                "firmware_id": firmware.pk,
            },
        )
        return format_html('<a href="{}">{}</a>', href, obj.firmware_name)


@register(ServedDownload)
class ServedDownloadAdmin(ReadOnlyModelAdmin):
    actions_row = ("reset_allowance",)
    list_display = (
        "user",
        "content_type",
        "object_id",
        "tier_badge",
        "access_rule",
        "user_package_id",
        "paid_amount",
        "charged_quota",
        "times_served",
        "served_at",
    )
    list_filter = (
        ("tier", ChoicesDropdownFilter),
        ("access_rule", ChoicesDropdownFilter),
        "charged_quota",
        ("served_at", RangeDateTimeFilter),
    )
    search_fields = ("user__email", "user__username")
    raw_id_fields = ("user",)

    def has_reset_permission(
        self, request: HttpRequest, _object_id: object | None = None
    ) -> bool:
        """Staff who decide access changes may give a user a fresh allowance."""
        return bool(user_has_perm(request.user, "firmwares.change_accesschangerequest"))

    @action(
        description=_("Reset re-download allowance"),
        icon="restart_alt",
        permissions=["reset"],
        url_path="reset-allowance",
        dialog=confirm_dialog(
            _("Reset the re-download allowance"),
            _(
                "Starts the free re-download window and count again for this file. "
                "Only free-file records have an allowance."
            ),
            ReasonForm,
            submit=_("Reset"),
        ),
    )
    def reset_allowance(
        self, request: HttpRequest, form: BaseDialogForm, object_id: str
    ) -> HttpResponse:
        """Give the user a fresh free re-download allowance for this file."""
        row = self.get_object(request, unquote(object_id))
        if row is None:
            raise Http404
        if reset_free_allowance(row):
            logger.info(
                "Re-download allowance reset for served download %s by %s: %s",
                row.pk,
                request.user,
                form.cleaned_data["reason"],
            )
            self.message_user(request, _("The allowance was reset."))
        else:
            self.message_user(
                request,
                _("Only free-file records have a re-download allowance."),
                messages.WARNING,
            )
        return htmx_redirect(return_url(request, change_url(self, row.pk)))

    @display(description=_("Tier"), ordering="tier", label=BADGE_TIER)
    def tier_badge(self, obj: ServedDownload) -> str:
        return obj.tier


@register(FirmwareStats)
class FirmwareStatsAdmin(ReadOnlyModelAdmin):
    list_display = (
        "content_type",
        "object_id",
        "date",
        "view_count",
        "successful_downloads",
    )
    list_filter = (("date", RangeDateFilter),)
