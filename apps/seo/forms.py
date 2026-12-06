from __future__ import annotations

import secrets

from django import forms

from .models import SEOSettings


class SEOSettingsForm(forms.ModelForm):
    generate_indexnow_key = forms.BooleanField(
        required=False, label="Generate a new IndexNow key"
    )

    class Meta:
        model = SEOSettings
        fields = (
            "seo_enabled",
            "sitemap_enabled",
            "auto_meta_enabled",
            "auto_schema_enabled",
            "auto_linking_enabled",
            "site_name",
            "title_separator",
            "default_description",
            "default_social_image",
            "organization_logo",
            "twitter_site",
            "min_firmware_for_model_index",
            "min_models_for_brand_index",
            "min_models_for_chipset_index",
            "min_posts_for_tag_index",
            "allow_ai_search_bots",
            "allow_ai_user_agents",
            "allow_ai_training_bots",
            "autonomy_mode",
            "crawl_max_pages",
            "crawl_delay_ms",
            "indexnow_enabled",
            "indexnow_key",
            "search_console_enabled",
            "pagespeed_enabled",
            "sitemap_page_size",
            "sitemap_images_enabled",
            "sitemap_news_enabled",
            "robots_crawl_delay",
            "security_contact",
            "security_policy_url",
            "security_expires",
            "humans_txt_enabled",
            "humans_txt",
        )

    def clean(self):
        cleaned = super().clean()
        if cleaned and cleaned.get("generate_indexnow_key"):
            cleaned["indexnow_key"] = secrets.token_hex(16)
            self.instance.indexnow_key = cleaned["indexnow_key"]
        return cleaned
