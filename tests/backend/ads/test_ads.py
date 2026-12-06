"""Regression tests for ads APIs, admin behavior, and placement rendering."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db import OperationalError
from django.template import Context
from django.test import (
    Client,
    RequestFactory,
    SimpleTestCase,
    TestCase,
    override_settings,
)
from django.urls import reverse

from apps.ads.admin import (
    AutoAdsScanResultAdmin,
    PlacementAssignmentAdmin,
    RewardedAdViewAdmin,
    ScanDiscoveryAdmin,
    TemplateAdExclusionAdmin,
)
from apps.ads.api import track_affiliate_click_sync
from apps.ads.models import (
    AdCreative,
    AdPlacement,
    AdsSettings,
    AffiliateClick,
    AffiliateProduct,
    AffiliateProvider,
    AutoAdsScanResult,
    Campaign,
    PlacementAssignment,
    RewardedAdView,
    ScanDiscovery,
    TemplateAdExclusion,
)
from apps.ads.services.rotation.engine import choose_creative
from apps.ads.tasks import _sync_amazon_products
from apps.ads.templatetags.ad_tags import render_ad_slot
from apps.users.models import CustomUser


class AmazonPaapiOptionalDependencyTests(SimpleTestCase):
    """Verify explicit behavior when the optional Amazon SDK is unavailable."""

    @patch(
        "apps.ads.tasks.import_module",
        side_effect=ModuleNotFoundError("paapi5-python-sdk"),
    )
    def test_missing_optional_sdk_returns_explicit_status(self, _mock_import_module):
        """Return a clear status instead of failing when the SDK is absent."""
        settings_obj = SimpleNamespace(
            amazon_paapi_enabled=True,
            amazon_paapi_access_key="test-access-key",
            get_amazon_paapi_secret_key=lambda: "test-secret-key",
            amazon_paapi_partner_tag="test-tag",
            amazon_paapi_region="us-east-1",
            amazon_paapi_marketplace="www.amazon.com",
            affiliate_products_fallback_keywords="",
        )

        with self.assertLogs("apps.ads.tasks", level="WARNING"):
            result = _sync_amazon_products(provider=None, settings_obj=settings_obj)

        self.assertEqual(
            result,
            {
                "status": "sdk_not_installed",
                "products_added": 0,
                "products_updated": 0,
            },
        )


class AdsAdminLabelTests(SimpleTestCase):
    """Verify admin labels are sourced from declared model choices."""

    def test_choice_labels_come_from_model_choices(self):
        """Render the expected labels for placement, scan, and reward states."""
        site = admin.AdminSite()
        assignment = PlacementAssignment(placement=AdPlacement(zone="header"))
        scan = AutoAdsScanResult(review_status=AutoAdsScanResult.ReviewStatus.APPROVED)
        discovery = ScanDiscovery(status=ScanDiscovery.Status.PENDING)
        view = RewardedAdView(status=RewardedAdView.Status.COMPLETED)

        self.assertEqual(
            PlacementAssignmentAdmin(PlacementAssignment, site).placement_zone(
                assignment
            ),
            "Header banner",
        )
        self.assertIn(
            "Completed",
            RewardedAdViewAdmin(RewardedAdView, site).status_badge(view),
        )
        self.assertIn(
            "Approved",
            AutoAdsScanResultAdmin(AutoAdsScanResult, site).review_badge(scan),
        )
        self.assertIn(
            "Pending",
            ScanDiscoveryAdmin(ScanDiscovery, site).status_badge(discovery),
        )


class TemplateAdExclusionAdminTests(TestCase):
    """Verify exclusion admin saves enforce and record an authenticated actor."""

    def test_new_exclusion_records_the_admin_user(self):
        """Record the authenticated staff user creating a new exclusion."""
        user = CustomUser.objects.create_user(
            username="ads-admin",
            email="ads-admin@example.test",
        )
        request = RequestFactory().post("/admin/ads/templateadexclusion/add/")
        request.user = user
        model_admin = TemplateAdExclusionAdmin(TemplateAdExclusion, admin.site)
        exclusion = TemplateAdExclusion(template_path="pages/ad-free.html")
        form = model_admin.get_form(request)(instance=exclusion)

        model_admin.save_model(request, exclusion, form, change=False)

        exclusion.refresh_from_db()
        self.assertEqual(exclusion.excluded_by, user)

    def test_anonymous_user_cannot_save_an_exclusion(self):
        """Reject exclusion creation when the request has no authenticated user."""
        request = RequestFactory().post("/admin/ads/templateadexclusion/add/")
        request.user = AnonymousUser()
        model_admin = TemplateAdExclusionAdmin(TemplateAdExclusion, admin.site)
        exclusion = TemplateAdExclusion(template_path="pages/anonymous.html")
        form = model_admin.get_form(request)(instance=exclusion)

        with self.assertRaises(PermissionDenied):
            model_admin.save_model(request, exclusion, form, change=False)

        self.assertFalse(TemplateAdExclusion.objects.exists())


@override_settings(
    ALLOWED_HOSTS=["testserver", "localhost"],
    ROOT_URLCONF="app.urls",
    SECURE_SSL_REDIRECT=False,
)
class AdsApiTests(TestCase):
    """Exercise ads API behavior and ad-slot eligibility."""

    def setUp(self) -> None:
        """Enable ads and create a browser client for each test."""
        # Use AdsSettings to enable/disable ads
        ads_settings = AdsSettings.get_solo()
        ads_settings.ads_enabled = True
        ads_settings.save()
        self.client = Client()

    def create_affiliate_product(self):
        """Create a provider-backed affiliate product for API tests."""
        provider = AffiliateProvider.objects.create(
            name="Test affiliate provider", provider_type="custom"
        )
        return AffiliateProduct.objects.create(
            provider=provider,
            name="Test accessory",
            slug="test-accessory",
            external_id="test-accessory-1",
            product_url="https://example.test/accessory",
        )

    def create_fill_ad(
        self,
        *,
        template_reference: str = "",
        creative_type: str = "banner",
        html: str = "",
    ):
        """Create a placement with an assigned creative for fill tests."""
        campaign = Campaign.objects.create(name="Fill endpoint campaign")
        placement = AdPlacement.objects.create(
            name=f"Fill endpoint placement {AdPlacement.objects.count()}",
            slug=f"fill-endpoint-{AdPlacement.objects.count()}",
            code=f"fill-endpoint-{AdPlacement.objects.count()}",
            template_reference=template_reference,
        )
        creative = AdCreative.objects.create(
            campaign=campaign,
            name="Fill endpoint creative",
            creative_type=creative_type,
            html=html,
            image_url="https://example.test/banner.png",
            click_url="https://example.test",
        )
        PlacementAssignment.objects.create(placement=placement, creative=creative)
        return placement, creative

    def test_affiliate_click_updates_product_and_records_event(self):
        """Record a click and increment its product without storing identifiers."""
        product = self.create_affiliate_product()

        result = track_affiliate_click_sync(
            product_id=product.pk,
            page_url="https://example.test/article",
            ip_address="203.0.113.17",
            user_agent="private-user-agent",
            session_id="private-session-key",
        )

        self.assertEqual(result["status"], "success")
        click = AffiliateClick.objects.get()
        self.assertEqual(click.page_url, "https://example.test/article")
        self.assertNotIn("ip_address", {field.name for field in click._meta.fields})
        self.assertNotIn("user_agent", {field.name for field in click._meta.fields})
        self.assertNotIn("session_id", {field.name for field in click._meta.fields})
        product.refresh_from_db()
        self.assertEqual(product.clicks, 1)

    def test_affiliate_click_database_failure_rolls_back_partial_event(self):
        """Roll back the click event when updating the product fails."""
        product = self.create_affiliate_product()
        original_filter = AffiliateProduct.objects.filter

        with (
            patch.object(
                AffiliateProduct.objects,
                "filter",
                side_effect=[
                    original_filter(id=product.pk),
                    OperationalError("simulated click counter failure"),
                ],
            ),
            self.assertLogs("apps.ads.api", level="ERROR"),
        ):
            result = track_affiliate_click_sync(product_id=product.pk)

        self.assertEqual(result["error"], "tracking_unavailable")
        self.assertEqual(AffiliateClick.objects.count(), 0)
        product.refresh_from_db()
        self.assertEqual(product.clicks, 0)

    @patch(
        "apps.ads.api.AdsSettings.get_solo",
        side_effect=OperationalError("simulated settings failure"),
    )
    def test_affiliate_products_settings_failure_returns_service_unavailable(
        self, _mock_get_solo
    ):
        """Return 503 when affiliate-product settings cannot be loaded."""
        with self.assertLogs("apps.ads.api", level="ERROR"):
            response = self.client.get(reverse("ads:get_affiliate_products"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(), {"ok": False, "error": "settings_unavailable"}
        )

    def test_affiliate_context_lookup_failure_returns_service_unavailable(self):
        """Return 503 when affiliate product context cannot be queried."""
        with (
            patch(
                "apps.ads.api.get_affiliate_products_settings",
                return_value={"enabled": True},
            ),
            patch(
                "apps.firmwares.models.Brand.objects.filter",
                side_effect=OperationalError("simulated brand lookup failure"),
            ),
            self.assertLogs("apps.ads.views", level="ERROR"),
        ):
            response = self.client.get(
                reverse("ads:get_affiliate_products"), {"brand_id": "1"}
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(), {"ok": False, "error": "products_unavailable"}
        )

    @patch("apps.ads.views._has_ads_consent", return_value=True)
    @patch(
        "apps.ads.api.track_affiliate_click_sync",
        return_value={"status": "error", "error": "tracking_unavailable"},
    )
    def test_affiliate_click_tracking_failure_returns_service_unavailable(
        self, _mock_track_click, _mock_consent
    ):
        """Return 503 when synchronous affiliate click tracking fails."""
        response = self.client.post(
            reverse("ads:track_affiliate_click"), {"product_id": "1"}
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(), {"ok": False, "error": "tracking_unavailable"}
        )

    @patch("apps.ads.api.track_affiliate_click_sync")
    def test_affiliate_click_without_consent_stores_nothing(self, track_click):
        """Skip click tracking when the visitor has not consented to ads."""
        response = self.client.post(
            reverse("ads:track_affiliate_click"), {"product_id": "1"}
        )

        self.assertEqual(response.json()["skipped"], "no_consent")
        track_click.assert_not_called()

    def test_fill_ad_disabled_returns_403(self):
        """Reject a fill request while ads are disabled."""
        ads_settings = AdsSettings.get_solo()
        ads_settings.ads_enabled = False
        ads_settings.save()
        url = reverse("ads:fill_ad")
        res = self.client.get(url, {"placement": "missing"})
        assert res.status_code == 403

    @patch("apps.ads.views._has_ads_consent", return_value=True)
    def test_fill_ad_returns_creative(self, _mock_consent):
        """Return the assigned creative for an eligible fill request."""
        campaign = Campaign.objects.create(name="C1")
        placement = AdPlacement.objects.create(
            name="Top",
            slug="top",
            code="top",
            allowed_types="banner",
            allowed_sizes="300x250",
            page_context="blog_detail",
        )
        creative = AdCreative.objects.create(
            campaign=campaign,
            name="Banner",
            creative_type="banner",
            image_url="https://example.com/banner.png",
            click_url="https://example.com",
        )
        PlacementAssignment.objects.create(placement=placement, creative=creative)
        url = reverse("ads:fill_ad")
        res = self.client.get(url, {"placement": placement.slug})
        assert res.status_code == 200
        payload = res.json()
        # If ok=False, the response has an error structure
        if payload.get("ok", True) is False:
            self.fail(f"fill_ad failed: {payload.get('error')}")
        assert "creative" in payload, f"Expected 'creative' in payload, got: {payload}"
        # creative is a dict with the creative details including 'creative' ID
        creative_data = payload["creative"]
        assert creative_data["creative"] == creative.pk
        assert creative_data["type"] == "banner"

    @patch("apps.ads.views._has_ads_consent", return_value=True)
    @patch("apps.ads.rewarded.user_is_ad_free", return_value=True)
    def test_fill_ad_honors_user_ad_free_reward(self, _mock_ad_free, _mock_consent):
        """Skip ads for a signed-in user with an active ad-free reward."""
        user = CustomUser.objects.create_user(
            email="ad-free@example.test", username="ad-free"
        )
        self.client.force_login(user)
        placement, _creative = self.create_fill_ad()

        response = self.client.get(
            reverse("ads:fill_ad"), {"placement": placement.slug}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "skipped": "ads_not_eligible"})

    @patch("apps.ads.views._has_ads_consent", return_value=True)
    def test_fill_ad_respects_template_exclusions(self, _mock_consent):
        """Skip ad delivery for a template excluded by staff."""
        excluded_template = "blog/post_detail.html"
        placement, _creative = self.create_fill_ad(template_reference=excluded_template)
        TemplateAdExclusion.objects.create(template_path=excluded_template)

        response = self.client.get(
            reverse("ads:fill_ad"), {"placement": placement.slug}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "skipped": "template_excluded"})

    @patch("apps.ads.views._has_ads_consent", return_value=True)
    def test_fill_ad_rejects_unvalidated_creative_markup(self, _mock_consent):
        """Reject creative markup that has not passed validation."""
        placement, _creative = self.create_fill_ad(
            creative_type="html", html='<img src="x" onerror="alert(1)">'
        )

        response = self.client.get(
            reverse("ads:fill_ad"), {"placement": placement.slug}
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"ok": False, "error": "creative_rejected"})

    def test_click_requires_consent(self):
        """Skip click recording when ad consent is missing."""
        placement = AdPlacement.objects.create(
            name="Top",
            slug="top",
            code="top",
            allowed_types="banner",
            allowed_sizes="300x250",
            page_context="blog_detail",
        )
        url = reverse("ads:record_click")
        res = self.client.post(url, {"placement": placement.slug})
        assert res.status_code == 200
        assert "skipped" in res.json()

    def test_rotation_allows_string_true_consent(self):
        """Allow creative rotation when consent is represented as a true string."""
        campaign = Campaign.objects.create(name="C1", type="direct")
        placement = AdPlacement.objects.create(
            name="Top",
            slug="top",
            code="top",
            allowed_types="banner",
            allowed_sizes="300x250",
            page_context="blog_detail",
        )
        creative = AdCreative.objects.create(
            campaign=campaign,
            name="Banner",
            creative_type="banner",
            image_url="https://example.com/banner.png",
            click_url="https://example.com",
        )
        PlacementAssignment.objects.create(placement=placement, creative=creative)
        context = {"consent_ads": "1", "page_context": placement.page_context}
        selected = choose_creative(placement, context)
        assert selected is not None

    def test_rotation_blocks_string_false_consent(self):
        """Block creative rotation when consent is represented as a false string."""
        campaign = Campaign.objects.create(name="C1", type="direct")
        placement = AdPlacement.objects.create(
            name="Top",
            slug="top",
            code="top",
            allowed_types="banner",
            allowed_sizes="300x250",
            page_context="blog_detail",
        )
        creative = AdCreative.objects.create(
            campaign=campaign,
            name="Banner",
            creative_type="banner",
            image_url="https://example.com/banner.png",
            click_url="https://example.com",
        )
        PlacementAssignment.objects.create(placement=placement, creative=creative)
        context = {"consent_ads": "0", "page_context": placement.page_context}
        selected = choose_creative(placement, context)
        assert selected is None

    def test_locked_inactive_campaign_is_not_eligible_for_rotation(self):
        """Exclude locked inactive campaigns from creative rotation."""
        campaign = Campaign.objects.create(
            name="Locked inactive campaign",
            type="direct",
            is_active=False,
            locked=True,
        )
        placement = AdPlacement.objects.create(
            name="Inactive campaign test placement",
            slug="inactive-campaign-test",
            code="inactive-campaign-test",
            allowed_types="banner",
            page_context="blog_detail",
        )
        creative = AdCreative.objects.create(
            campaign=campaign,
            name="Inactive campaign creative",
            creative_type="banner",
            image_url="https://example.com/banner.png",
        )
        PlacementAssignment.objects.create(placement=placement, creative=creative)

        selected = choose_creative(
            placement,
            {"consent_ads": True, "page_context": placement.page_context},
        )

        self.assertIsNone(selected)

    def test_unfilled_public_placement_has_csp_compatible_disclosure(self):
        """Render an accessible disclosure without inline styles or placeholders."""
        placement = AdPlacement.objects.create(
            name="Homepage banner",
            slug="homepage-banner",
            code="after-hero",
        )

        markup = render_ad_slot(Context({}), placement.code)

        self.assertIn('aria-label="Advertisement: Homepage banner"', markup)
        self.assertIn("Advertisement", markup)
        self.assertNotIn("style=", markup)
        self.assertNotIn("Your Ad Here", markup)
