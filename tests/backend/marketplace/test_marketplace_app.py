"""Tests for marketplace app."""

from __future__ import annotations

from decimal import Decimal

from django.contrib import admin
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AppRegistry
from apps.marketplace import services
from apps.marketplace import urls as marketplace_urls
from apps.marketplace.models import (
    Listing,
    SellerEarning,
    SellerProfile,
    SellerVerification,
)
from apps.users.models import CustomUser

PASSWORD = "Pass-12345!"


class MarketplaceTestCase(TestCase):
    """Marketplace test case."""

    def setUp(self):
        user_model = CustomUser

        def make(name: str, **extra):
            return user_model.objects.create_user(
                username=name,
                email=f"{name}@example.com",
                password=PASSWORD,
                email_verified_at=timezone.now(),
                **extra,
            )

        self.seller_user = make("seller_user")
        self.other_user = make("other_user")
        self.staff = make("market_staff", is_staff=True, is_superuser=True)
        self.seller = SellerProfile.objects.create(
            user=self.seller_user, display_name="Seller One", verified=True
        )
        self.listing = Listing.objects.create(
            seller=self.seller,
            title="Rare tool",
            description="Hand-picked",
            price=Decimal("20.00"),
            status=Listing.Status.APPROVED,
        )


class VisibilityTests(MarketplaceTestCase):
    """Visibility tests."""

    def test_only_approved_active_listings_of_verified_sellers_are_public(self):
        """Only approved active listings of verified sellers are public."""
        pending = Listing.objects.create(
            seller=self.seller, title="Pending item", price=1
        )
        hidden = Listing.objects.create(
            seller=self.seller,
            title="Hidden item",
            price=1,
            status=Listing.Status.APPROVED,
            is_active=False,
        )
        unverified = SellerProfile.objects.create(
            user=self.other_user, display_name="Unverified"
        )
        stranger = Listing.objects.create(
            seller=unverified,
            title="Stranger item",
            price=1,
            status=Listing.Status.APPROVED,
        )

        response = self.client.get(reverse("marketplace:listing_browse"))

        self.assertContains(response, "Rare tool")
        for listing in (pending, hidden, stranger):
            with self.subTest(listing=listing.title):
                self.assertNotContains(response, listing.title)
                self.assertEqual(
                    self.client.get(listing.get_absolute_url()).status_code, 404
                )

    def test_owner_can_preview_a_pending_listing_but_others_cannot(self):
        """Owner can preview a pending listing but others cannot."""
        pending = Listing.objects.create(
            seller=self.seller, title="Pending item", price=1
        )
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(pending.get_absolute_url()).status_code, 404)

        self.client.force_login(self.seller_user)
        self.assertEqual(self.client.get(pending.get_absolute_url()).status_code, 200)

    def test_search_sort_and_htmx_fragment(self):
        """Search sort and HTMX fragment."""
        Listing.objects.create(
            seller=self.seller,
            title="Cheap cable",
            price=2,
            status=Listing.Status.APPROVED,
        )
        url = reverse("marketplace:listing_browse")

        response = self.client.get(url, {"q": "cable", "sort": "price"})
        self.assertContains(response, "Cheap cable")
        self.assertNotContains(response, "Rare tool")

        fragment = self.client.get(url, HTTP_HX_REQUEST="true")
        self.assertContains(fragment, "Rare tool")
        self.assertNotContains(fragment, "<!doctype html>")

    def test_view_count_is_counted_once_per_session_and_not_for_the_owner(self):
        """View count is counted once per session and not for the owner."""
        url = self.listing.get_absolute_url()
        self.client.get(url)
        self.client.get(url)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.view_count, 1)

        self.client.force_login(self.seller_user)
        self.client.get(url)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.view_count, 1)

    def test_seller_profile_is_public_only_for_approved_sellers(self):
        """Seller profile is public only for approved sellers."""
        self.assertEqual(
            self.client.get(self.seller.get_absolute_url()).status_code, 200
        )
        self.seller.verified = False
        self.seller.save()
        self.assertEqual(
            self.client.get(self.seller.get_absolute_url()).status_code, 404
        )

    def test_detail_states_that_checkout_is_not_available(self):
        """Detail states that checkout is not available."""
        response = self.client.get(self.listing.get_absolute_url())

        self.assertContains(response, "Online checkout is not available")


class SellerListingTests(MarketplaceTestCase):
    """Seller listing tests."""

    def test_new_listings_start_pending_and_validate_discount(self):
        """New listings start pending and validate discount."""
        self.client.force_login(self.seller_user)
        url = reverse("marketplace:my_listings")

        bad = self.client.post(
            url, {"title": "Bad", "price": "5.00", "discount_price": "9.00"}
        )
        self.assertEqual(bad.status_code, 200)
        self.assertFalse(Listing.objects.filter(title="Bad").exists())

        self.client.post(url, {"title": "Good", "price": "5.00"})
        good = Listing.objects.get(title="Good")
        self.assertEqual(good.status, Listing.Status.PENDING)
        self.assertEqual(good.seller, self.seller)

    def test_user_without_a_profile_is_sent_to_onboarding(self):
        """User without a profile is sent to onboarding."""
        self.client.force_login(self.other_user)

        for name in ("marketplace:my_listings", "marketplace:dashboard"):
            with self.subTest(route=name):
                response = self.client.get(reverse(name))
                self.assertRedirects(
                    response,
                    reverse("marketplace:become_seller"),
                    fetch_redirect_response=False,
                )

    def test_unapproved_seller_cannot_manage_listings_and_sees_the_status_page(self):
        """Unapproved seller cannot manage listings and sees the status page."""
        SellerProfile.objects.create(user=self.other_user, display_name="Other")
        self.client.force_login(self.other_user)

        for name in ("marketplace:my_listings", "marketplace:dashboard"):
            with self.subTest(route=name):
                self.assertRedirects(
                    self.client.get(reverse(name)),
                    reverse("marketplace:application_status"),
                    fetch_redirect_response=False,
                )
        denied = self.client.post(
            reverse("marketplace:my_listings"), {"title": "X", "price": "1"}
        )
        self.assertEqual(denied.status_code, 302)
        self.assertFalse(Listing.objects.filter(title="X").exists())

    def test_only_the_owner_can_toggle_a_listing(self):
        """Only the owner can toggle a listing."""
        url = reverse("marketplace:toggle_listing", kwargs={"pk": self.listing.pk})
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.post(url).status_code, 404)
        SellerProfile.objects.create(user=self.other_user, display_name="Other")
        self.assertEqual(self.client.post(url).status_code, 404)
        self.listing.refresh_from_db()
        self.assertTrue(self.listing.is_active)

        self.client.force_login(self.seller_user)
        self.client.post(url)
        self.listing.refresh_from_db()
        self.assertFalse(self.listing.is_active)

    def test_state_changing_routes_enforce_csrf_and_post(self):
        """State changing routes enforce CSRF and post."""
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.seller_user)
        url = reverse("marketplace:toggle_listing", kwargs={"pk": self.listing.pk})

        self.assertEqual(csrf_client.post(url).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_no_api_routes_are_exposed(self):
        """No API routes are exposed."""
        names = {route.name for route in marketplace_urls.urlpatterns}

        self.assertFalse({name for name in names if name and "api" in name})

    def test_the_removed_verification_route_is_gone(self):
        """The removed verification route is gone."""
        names = {route.name for route in marketplace_urls.urlpatterns}

        self.assertNotIn("request_verification", names)


class ModerationTests(MarketplaceTestCase):
    """Moderation tests."""

    def setUp(self):
        super().setUp()
        self.pending_seller = SellerProfile.objects.create(
            user=self.other_user, display_name="Applicant"
        )
        self.verification = SellerVerification.objects.create(
            seller=self.pending_seller, evidence="My site"
        )

    def test_only_one_pending_verification_per_seller(self):
        """Only one pending verification per seller."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            SellerVerification.objects.create(
                seller=self.pending_seller, evidence="duplicate pending"
            )

    def test_approval_verifies_the_seller_once(self):
        """Approval verifies the seller once."""
        services.review_verification(
            self.verification.pk, reviewer=self.staff, approve=True, reason="ok"
        )

        self.pending_seller.refresh_from_db()
        self.verification.refresh_from_db()
        self.assertTrue(self.pending_seller.verified)
        self.assertEqual(self.verification.reviewer, self.staff)
        self.assertIsNotNone(self.verification.reviewed_at)
        with self.assertRaises(services.MarketplaceError):
            services.review_verification(
                self.verification.pk, reviewer=self.staff, approve=False, reason="x"
            )

    def test_rejection_requires_a_reason_and_keeps_the_seller_unverified(self):
        """Rejection requires a reason and keeps the seller unverified."""
        with self.assertRaises(services.MarketplaceError):
            services.review_verification(
                self.verification.pk, reviewer=self.staff, approve=False, reason="  "
            )
        self.verification.refresh_from_db()
        self.assertEqual(self.verification.status, SellerVerification.Status.PENDING)

        services.review_verification(
            self.verification.pk, reviewer=self.staff, approve=False, reason="no proof"
        )

        self.pending_seller.refresh_from_db()
        self.verification.refresh_from_db()
        self.assertFalse(self.pending_seller.verified)
        self.assertEqual(self.verification.review_reason, "no proof")

    def test_listing_review_stamps_the_reviewer_and_cannot_repeat(self):
        """Listing review stamps the reviewer and cannot repeat."""
        listing = Listing.objects.create(seller=self.seller, title="Review me", price=3)

        services.review_listing(listing.pk, reviewer=self.staff, approve=True)

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.APPROVED)
        self.assertEqual(listing.reviewed_by, self.staff)
        with self.assertRaises(services.MarketplaceError):
            services.review_listing(listing.pk, reviewer=self.staff, approve=False)

    def test_discount_cannot_exceed_price_in_the_database(self):
        """Discount cannot exceed price in the database."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            Listing.objects.create(
                seller=self.seller, title="Bad", price=5, discount_price=9
            )

    def test_admin_actions_review_listings(self):
        """Admin actions review listings."""
        listing = Listing.objects.create(
            seller=self.seller, title="Admin review", price=3
        )
        self.client.force_login(self.staff)

        self.client.post(
            reverse("admin:marketplace_listing_changelist"),
            {"action": "approve", "_selected_action": [listing.pk]},
        )

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.APPROVED)

    def test_every_model_is_registered_in_the_admin(self):
        """Every model is registered in the admin."""
        for model in (SellerProfile, SellerVerification, SellerEarning, Listing):
            with self.subTest(model=model.__name__):
                self.assertTrue(admin.site.is_registered(model))


class FeatureFlagTests(MarketplaceTestCase):
    """Feature flag tests."""

    def test_disabling_the_app_registry_flag_hides_the_marketplace(self):
        """Disabling the app registry flag hides the marketplace."""
        registry = AppRegistry.get_solo()
        registry.marketplace_enabled = False
        registry.save()

        for name in (
            "marketplace:listing_browse",
            "marketplace:become_seller",
            "marketplace:dashboard",
        ):
            with self.subTest(route=name):
                self.client.force_login(self.seller_user)
                self.assertEqual(self.client.get(reverse(name)).status_code, 404)
