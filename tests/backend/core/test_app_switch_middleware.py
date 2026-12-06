"""Tests for app switch middleware."""

from django.test import TestCase

from apps.core.models import AppRegistry


class AppSwitchMiddlewareTests(TestCase):
    """App switch middleware tests."""

    def test_disabled_app_hides_public_routes_and_root_home(self) -> None:
        """Disabled app hides public routes and root home."""
        registry = AppRegistry.get_solo()
        registry.firmwares_enabled = False
        registry.consent_enabled = False
        registry.tags_enabled = False
        registry.save()

        for path in (
            "/",
            "/firmwares/",
            "/firmwares/brands/",
            "/consent/",
            "/tags/",
            "/d/test-code/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_unrelated_health_route_stays_available_when_apps_are_disabled(
        self,
    ) -> None:
        """Unrelated health route stays available when apps are disabled."""
        registry = AppRegistry.get_solo()
        registry.firmwares_enabled = False
        registry.save()

        self.assertEqual(self.client.get("/health/live/").status_code, 200)
