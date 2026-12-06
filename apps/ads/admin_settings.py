"""Admin registration and configuration form for ads settings."""

from __future__ import annotations

from typing import Any

from django import forms
from django.contrib import admin
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from apps.core.admin_base import SingletonModelAdmin

from .models import AdsSettings


class AdsSettingsForm(forms.ModelForm):
    """Keep the stored Amazon PA-API secret encrypted and write-only."""

    new_amazon_paapi_secret_key = forms.CharField(
        label=_("Amazon PA-API secret key"),
        required=False,
        strip=False,
        widget=forms.PasswordInput(
            render_value=False, attrs={"autocomplete": "new-password"}
        ),
    )

    class Meta:
        model = AdsSettings
        fields = (
            "ads_enabled",
            "affiliate_enabled",
            "ad_networks_enabled",
            "ad_aggressiveness_level",
            "auto_ads_enabled",
            "auto_ads_scan_interval",
            "auto_ads_in_article",
            "auto_ads_in_feed",
            "auto_ads_anchor",
            "auto_ads_vignette",
            "auto_ads_sidebar",
            "rewarded_ads_enabled",
            "adsense_enabled",
            "adsense_publisher_id",
            "adsense_auto_ads",
            "medianet_enabled",
            "medianet_customer_id",
            "ezoic_enabled",
            "ezoic_site_id",
            "adthrive_enabled",
            "adthrive_site_id",
            "mediavine_enabled",
            "mediavine_site_id",
            "propellerads_enabled",
            "propellerads_zone_id",
            "amazon_ads_enabled",
            "amazon_ads_publisher_id",
            "infolinks_enabled",
            "infolinks_pid",
            "carbon_enabled",
            "carbon_serve_id",
            "buysellads_enabled",
            "buysellads_zone_id",
            "header_bidding_enabled",
            "prebid_timeout_ms",
            "prebid_bidders",
            "native_ads_enabled",
            "native_ads_style",
            "max_ads_per_page",
            "min_content_between_ads",
            "refresh_interval_seconds",
            "lazy_load_ads",
            "excluded_pages",
            "excluded_categories",
            "excluded_user_roles",
            "affiliate_products_enabled",
            "affiliate_products_max_per_page",
            "affiliate_products_cache_hours",
            "affiliate_products_auto_fetch",
            "affiliate_products_show_on_firmware",
            "affiliate_products_show_on_model",
            "affiliate_products_show_on_brand",
            "affiliate_products_show_on_blog",
            "affiliate_products_fallback_keywords",
            "amazon_paapi_enabled",
            "amazon_paapi_access_key",
            "amazon_paapi_partner_tag",
            "amazon_paapi_region",
            "amazon_paapi_marketplace",
            "custom_config",
            "new_amazon_paapi_secret_key",
        )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.amazon_paapi_secret_key:
            self.fields["new_amazon_paapi_secret_key"].help_text = _(
                "A value is stored (encrypted). Leave blank to keep it."
            )

    def clean(self) -> dict[str, Any]:
        cleaned: dict[str, Any] = super().clean() or {}
        secret = cleaned.get("new_amazon_paapi_secret_key")
        if secret:
            try:
                self.instance.set_amazon_paapi_secret_key(secret)
            except ImproperlyConfigured:
                self.add_error(
                    "new_amazon_paapi_secret_key",
                    _(
                        "The secret cannot be encrypted because FERNET_KEY is not "
                        "configured. Nothing was saved."
                    ),
                )
        return cleaned


@admin.register(AdsSettings)
class AdsSettingsAdmin(SingletonModelAdmin):
    """Configure global ad, rewarded-ad, and affiliate controls."""

    form = AdsSettingsForm
    list_display = (
        "ads_enabled",
        "auto_ads_enabled",
        "rewarded_ads_enabled",
        "affiliate_products_enabled",
        "ad_aggressiveness_level",
    )
    fieldsets = (
        (
            _("Master controls"),
            {
                "fields": (
                    "ads_enabled",
                    "affiliate_enabled",
                    "ad_networks_enabled",
                    "ad_aggressiveness_level",
                ),
            },
        ),
        (
            _("Auto ads"),
            {
                "classes": ("tab",),
                "fields": (
                    "auto_ads_enabled",
                    "auto_ads_scan_interval",
                    "auto_ads_in_article",
                    "auto_ads_in_feed",
                    "auto_ads_anchor",
                    "auto_ads_vignette",
                    "auto_ads_sidebar",
                ),
            },
        ),
        (
            _("Rewarded ads"),
            {
                "classes": ("tab",),
                "fields": ("rewarded_ads_enabled",),
                "description": _(
                    "Master switch only. What each rewarded ad gives, its limits and "
                    "the watch time are set per Rewarded Ad Config; credits are set in "
                    "Credits economy → Reward rules."
                ),
            },
        ),
        (
            _("Affiliate products"),
            {
                "classes": ("tab",),
                "fields": (
                    "affiliate_products_enabled",
                    "affiliate_products_max_per_page",
                    "affiliate_products_cache_hours",
                    "affiliate_products_auto_fetch",
                    "affiliate_products_show_on_firmware",
                    "affiliate_products_show_on_model",
                    "affiliate_products_show_on_brand",
                    "affiliate_products_show_on_blog",
                    "affiliate_products_fallback_keywords",
                    "amazon_paapi_enabled",
                    "amazon_paapi_access_key",
                    "new_amazon_paapi_secret_key",
                    "amazon_paapi_partner_tag",
                    "amazon_paapi_region",
                    "amazon_paapi_marketplace",
                ),
            },
        ),
        (
            _("Networks"),
            {
                "classes": ("tab",),
                "fields": (
                    "adsense_enabled",
                    "adsense_publisher_id",
                    "adsense_auto_ads",
                    "medianet_enabled",
                    "medianet_customer_id",
                    "ezoic_enabled",
                    "ezoic_site_id",
                    "adthrive_enabled",
                    "adthrive_site_id",
                    "mediavine_enabled",
                    "mediavine_site_id",
                    "propellerads_enabled",
                    "propellerads_zone_id",
                    "amazon_ads_enabled",
                    "amazon_ads_publisher_id",
                    "infolinks_enabled",
                    "infolinks_pid",
                    "carbon_enabled",
                    "carbon_serve_id",
                    "buysellads_enabled",
                    "buysellads_zone_id",
                ),
            },
        ),
        (
            _("Optimisation"),
            {
                "classes": ("tab",),
                "fields": (
                    "header_bidding_enabled",
                    "prebid_timeout_ms",
                    "prebid_bidders",
                    "native_ads_enabled",
                    "native_ads_style",
                ),
            },
        ),
        (
            _("Privacy & limits"),
            {
                "classes": ("tab",),
                "fields": (
                    "max_ads_per_page",
                    "min_content_between_ads",
                    "refresh_interval_seconds",
                    "lazy_load_ads",
                    "excluded_pages",
                    "excluded_categories",
                    "excluded_user_roles",
                    "custom_config",
                ),
            },
        ),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False
