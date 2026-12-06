"""Tests for middleware."""

from __future__ import annotations

from urllib.parse import urlencode

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils.cache import add_never_cache_headers

from apps.core.middleware.frontend_response_policy import (
    FrontendResponsePolicyMiddleware,
)
from apps.users.models import CustomUser


def make_user(email: str, username: str, **extra):
    """Make user."""
    user = CustomUser.objects.create_user(
        email=email, username=username, password="A-valid-password-983!", **extra
    )
    EmailAddress.objects.create(user=user, email=email, primary=True, verified=True)
    return user


class CorrelationIdTests(TestCase):
    """Correlation ID tests."""

    def test_a_valid_inbound_id_is_reused_and_returned(self):
        """A valid inbound ID is reused and returned."""
        response = self.client.get(
            reverse("health-live"), HTTP_X_REQUEST_ID="abc-12345"
        )

        self.assertEqual(response["X-Request-ID"], "abc-12345")

    def test_unsafe_inbound_ids_are_replaced(self):
        """Unsafe inbound IDs are replaced."""
        response = self.client.get(
            reverse("health-live"), HTTP_X_REQUEST_ID="x\nINJECTED log line"
        )

        self.assertNotIn("INJECTED", response["X-Request-ID"])
        self.assertRegex(response["X-Request-ID"], r"^[0-9a-f-]{36}$")

    def test_every_response_carries_an_id(self):
        """Every response carries an ID."""
        self.assertTrue(self.client.get(reverse("health-live"))["X-Request-ID"])


class FrontendResponsePolicyTests(TestCase):
    """Verify HTML response variation and authenticated cache controls."""

    def test_html_responses_vary_on_htmx_request_headers(self):
        """HTML varies on both HTMX request-type headers."""
        response = self.client.get(reverse("home"))

        self.assertIn("HX-Request", response["Vary"])
        self.assertIn("HX-Request-Type", response["Vary"])

    def test_authenticated_html_is_not_cached(self):
        """Authenticated HTML responses cannot be stored by shared caches."""
        self.client.force_login(make_user("private@example.com", "private"))

        response = self.client.get(reverse("home"))

        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_view_cache_directives_are_merged_not_replaced(self):
        """A view's own never_cache directives survive the private/no-store policy."""
        request = RequestFactory().get("/")
        request.user = make_user("merge@example.com", "merge")
        response = HttpResponse("<p>ok</p>", content_type="text/html")
        add_never_cache_headers(response)

        result = FrontendResponsePolicyMiddleware(lambda _request: response)(request)

        directives = {
            part.strip() for part in result["Cache-Control"].split(",") if part.strip()
        }
        self.assertTrue(
            {"max-age=0", "no-cache", "must-revalidate", "private", "no-store"}
            <= directives
        )

    def test_non_html_responses_are_not_marked_as_htmx_variants(self):
        """Non-HTML responses do not receive frontend variation headers."""
        response = self.client.get(reverse("health-live"))

        self.assertNotIn("HX-Request", response.get("Vary", ""))
        self.assertNotIn("HX-Request-Type", response.get("Vary", ""))


@override_settings(MAINTENANCE_MODE=True)
class MaintenanceModeTests(TestCase):
    """Maintenance mode tests."""

    def test_visitors_get_a_503_with_retry_after(self):
        """Visitors get a 503 with retry after."""
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "300")

    def test_health_probes_and_sign_in_stay_reachable(self):
        """Health probes and sign in stay reachable."""
        self.assertEqual(self.client.get(reverse("health-live")).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("users:account_login")).status_code, 200
        )

    def test_staff_can_still_browse_the_site(self):
        """Staff can still browse the site."""
        staff = make_user("maint-staff@example.com", "maintstaff", is_staff=True)
        self.client.force_login(staff)

        self.assertEqual(self.client.get(reverse("home")).status_code, 200)

    def test_disabled_by_default(self):
        """Disabled by default."""
        with override_settings(MAINTENANCE_MODE=False):
            self.assertEqual(self.client.get(reverse("home")).status_code, 200)


class PasswordResetThrottleTests(TestCase):
    """Password reset throttle tests."""

    def setUp(self):
        cache.clear()
        make_user("reset-throttle@example.com", "resetthrottle")

    def post_reset(self, email="reset-throttle@example.com", **extra):
        """Post reset."""
        return self.client.post("/accounts/password/reset/", {"email": email}, **extra)

    def test_repeated_requests_for_one_address_are_throttled(self):
        """Repeated requests for one address are throttled."""
        statuses = [self.post_reset().status_code for _ in range(4)]

        self.assertEqual(statuses[:3], [302, 302, 302])
        self.assertEqual(statuses[3], 429)

    def test_spoofed_forwarded_headers_do_not_reset_the_limit(self):
        """Spoofed forwarded headers do not reset the limit."""
        for index in range(3):
            self.post_reset(HTTP_X_FORWARDED_FOR=f"9.9.9.{index}")

        response = self.post_reset(HTTP_X_FORWARDED_FOR="9.9.9.99")

        self.assertEqual(response.status_code, 429)


@override_settings(REQUIRE_PROFILE_COMPLETION=True)
class ProfileCompletionMiddlewareTests(TestCase):
    """Profile completion middleware tests."""

    def social_user(self, completed: bool):
        """Return social user."""
        user = make_user(
            f"social-{completed}@example.com",
            f"social{completed}",
            profile_completed=completed,
        )
        SocialAccount.objects.create(
            user=user, provider="google", uid=f"uid-{completed}"
        )
        return user

    def test_incomplete_social_users_are_sent_to_onboarding(self):
        """Incomplete social users are sent to onboarding."""
        self.client.force_login(self.social_user(False))

        response = self.client.get(reverse("users:dashboard"))

        # The page is reached again after onboarding, so the target travels along.
        onboarding = reverse("users:tell_us_about_you")
        query = urlencode({"next": reverse("users:dashboard")})
        self.assertRedirects(
            response, f"{onboarding}?{query}", fetch_redirect_response=False
        )

    def test_onboarding_page_and_health_are_exempt(self):
        """Onboarding page and health are exempt."""
        self.client.force_login(self.social_user(False))

        self.assertEqual(
            self.client.get(reverse("users:tell_us_about_you")).status_code, 200
        )
        self.assertEqual(self.client.get(reverse("health-live")).status_code, 200)

    def test_completed_profiles_and_password_users_are_not_redirected(self):
        """Completed profiles and password users are not redirected."""
        self.client.force_login(self.social_user(True))
        self.assertEqual(self.client.get(reverse("users:dashboard")).status_code, 200)

        password_user = make_user(
            "pw-user@example.com", "pwuser", profile_completed=False
        )
        self.client.force_login(password_user)
        self.assertNotEqual(
            self.client.get(reverse("users:dashboard")).get("Location"),
            reverse("users:tell_us_about_you"),
        )

    @override_settings(REQUIRE_PROFILE_COMPLETION=False)
    def test_inactive_when_the_setting_is_off(self):
        """Inactive when the setting is off."""
        self.client.force_login(self.social_user(False))

        self.assertEqual(self.client.get(reverse("users:dashboard")).status_code, 200)
