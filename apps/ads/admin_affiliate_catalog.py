"""Admin registrations for affiliate providers, products and click records."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar

from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from apps.core.admin_base import (
    ModelAdmin,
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

from .admin_common import AUDIT_FIELDSET, AuditedModelAdmin
from .admin_delivery import WriteOnlyCredentialsForm
from .models import (
    AffiliateClick,
    AffiliateProduct,
    AffiliateProductCategory,
    AffiliateProductMatch,
    AffiliateProvider,
)


# Affiliate catalogue
# --------------------------------------------------------------------------
@admin.register(AffiliateProvider)
class AffiliateProviderAdmin(AuditedModelAdmin):
    """Manage affiliate providers and their credentials."""

    form = WriteOnlyCredentialsForm
    list_display = ("name", "provider_type", "is_enabled", "priority", "products_count")
    list_filter = (
        ("provider_type", ChoicesDropdownFilter),
        ("is_enabled", BooleanRadioFilter),
    )
    search_fields = ("name", "associate_tag")
    readonly_fields = (
        "created_by",
        "updated_by",
        "last_sync_at",
        "sync_status",
        "products_count",
    )
    fieldsets = (
        (None, {"fields": ("name", "provider_type", "is_enabled", "priority")}),
        (
            _("API credentials"),
            {
                "classes": ("tab",),
                "fields": (
                    "new_api_key",
                    "new_api_secret",
                    "associate_tag",
                    "partner_id",
                ),
            },
        ),
        (
            _("Configuration"),
            {
                "classes": ("tab",),
                "fields": (
                    "api_endpoint",
                    "api_region",
                    "marketplace",
                    "default_tracking_params",
                    "commission_rate",
                    "cookie_duration_days",
                ),
            },
        ),
        (
            _("Sync status"),
            {
                "classes": ("tab",),
                "fields": ("last_sync_at", "sync_status", "products_count"),
            },
        ),
        AUDIT_FIELDSET,
    )


@admin.register(AffiliateProductCategory)
class AffiliateProductCategoryAdmin(ModelAdmin):
    """Manage targeting categories for affiliate products."""

    list_display = ("name", "slug", "parent", "is_active")
    list_filter = (
        ("is_active", BooleanRadioFilter),
        ("parent", RelatedDropdownFilter),
    )
    search_fields = ("name", "slug", "device_keywords")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    raw_id_fields = ("parent",)
    list_select_related = ("parent",)
    fieldsets = (
        (None, {"fields": ("name", "slug", "parent", "is_active")}),
        (_("Targeting"), {"fields": ("device_keywords", "brand_match", "icon")}),
    )


class AffiliateProductMatchInline(TabularInline):
    """Edit content matches inline with an affiliate product."""

    model = AffiliateProductMatch
    tab = True
    fields = (
        "brand",
        "model",
        "variant",
        "blog_post",
        "match_type",
        "relevance_score",
        "is_pinned",
        "is_hidden",
    )
    raw_id_fields = ("brand", "model", "variant", "blog_post")


@admin.register(AffiliateProduct)
class AffiliateProductAdmin(AuditedModelAdmin):
    """Manage affiliate products, targeting, and performance data."""

    list_display = (
        "name",
        "provider",
        "product_type",
        "display_price",
        "rating_stars",
        "is_enabled",
        "is_in_stock",
        "clicks",
        "conversions",
    )
    list_filter = (
        ("provider", RelatedDropdownFilter),
        ("product_type", ChoicesDropdownFilter),
        ("category", RelatedDropdownFilter),
        ("is_enabled", BooleanRadioFilter),
        ("is_in_stock", BooleanRadioFilter),
        ("is_universal", BooleanRadioFilter),
    )
    search_fields = ("name", "external_id", "asin", "target_keywords")
    readonly_fields = (
        "created_by",
        "updated_by",
        "price_updated_at",
        "impressions",
        "clicks",
        "conversions",
        "revenue",
    )
    raw_id_fields = ("provider", "category")
    list_select_related = ("provider",)
    inlines = (AffiliateProductMatchInline,)
    filter_horizontal = ("target_brands", "target_models")
    prepopulated_fields: ClassVar[dict[str, Sequence[str]]] = {"slug": ("name",)}
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "provider",
                    "category",
                    "name",
                    "slug",
                    "description",
                    "product_type",
                )
            },
        ),
        (
            _("Pricing & links"),
            {
                "classes": ("tab",),
                "fields": (
                    "price",
                    "sale_price",
                    "currency",
                    "price_updated_at",
                    "product_url",
                    "affiliate_url",
                    "external_id",
                    "asin",
                    "upc",
                    "ean",
                ),
            },
        ),
        (
            _("Images"),
            {
                "classes": ("tab",),
                "fields": ("image_url", "thumbnail_url", "additional_images"),
            },
        ),
        (
            _("Targeting & status"),
            {
                "classes": ("tab",),
                "fields": (
                    "target_brands",
                    "target_models",
                    "target_keywords",
                    "is_universal",
                    "rating",
                    "review_count",
                    "is_enabled",
                    "is_in_stock",
                    "availability_message",
                ),
            },
        ),
        (
            _("Performance"),
            {
                "classes": ("tab",),
                "fields": (
                    "impressions",
                    "clicks",
                    "conversions",
                    "revenue",
                    "relevance_score",
                    "api_data",
                ),
            },
        ),
        AUDIT_FIELDSET,
    )

    @display(description=_("Price"), ordering="price")
    def display_price(self, obj: AffiliateProduct) -> str:
        """Return the sale price when available, otherwise the standard price."""
        if obj.sale_price and obj.sale_price < obj.price:
            return f"{obj.currency} {obj.sale_price} (was {obj.price})"
        return f"{obj.currency} {obj.get_display_price()}"

    @display(description=_("Rating"), ordering="rating")
    def rating_stars(self, obj: AffiliateProduct) -> str:
        """Render the product's five-point rating and review count."""
        filled = max(0, min(5, int(obj.rating)))
        return f"{'★' * filled}{'☆' * (5 - filled)} ({obj.review_count})"


@admin.register(AffiliateProductMatch)
class AffiliateProductMatchAdmin(ModelAdmin):
    """Manage affiliate-product matches to site content."""

    list_display = (
        "product",
        "target_display",
        "match_type",
        "relevance_score",
        "is_pinned",
        "is_hidden",
    )
    list_filter = (
        ("match_type", ChoicesDropdownFilter),
        ("is_pinned", BooleanRadioFilter),
        ("is_hidden", BooleanRadioFilter),
    )
    search_fields = ("product__name", "brand__name", "model__name")
    raw_id_fields = ("product", "brand", "model", "variant", "blog_post")
    list_select_related = ("product", "brand", "model", "variant", "blog_post")

    @display(description=_("Target"))
    def target_display(self, obj: AffiliateProductMatch) -> str:
        """Return the first linked content target for this match."""
        target = obj.brand or obj.model or obj.variant or obj.blog_post
        return str(target) if target else "—"


@admin.register(AffiliateClick)
class AffiliateClickAdmin(ReadOnlyModelAdmin):
    """Review read-only affiliate click records."""

    list_display = ("product", "provider", "user", "country", "created_at")
    list_filter = (
        ("provider", RelatedDropdownFilter),
        "country",
        ("created_at", RangeDateTimeFilter),
    )
    search_fields = ("product__name", "user__email", "page_url")
    readonly_fields = (
        "product",
        "provider",
        "user",
        "page_url",
        "referrer",
        "brand_slug",
        "model_slug",
        "firmware_id",
        "blog_slug",
        "country",
        "region",
        "created_at",
    )
    date_hierarchy = "created_at"
    list_select_related = ("product", "provider", "user")


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------
