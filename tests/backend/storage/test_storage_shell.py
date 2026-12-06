"""The storage status page renders inside the staff console shell."""

from __future__ import annotations

from django.test import Client, TestCase
from django.urls import reverse

from apps.users.models import CustomUser


class StorageStatusShellTests(TestCase):
    """Storage status shell tests."""

    def setUp(self):
        user_model = CustomUser
        self.staff = user_model.objects.create_user(
            username="ss-staff", email="ss-staff@example.test", is_staff=True
        )
        self.member = user_model.objects.create_user(
            username="ss-member", email="ss-member@example.test"
        )
        self.url = reverse("storage:status")

    def test_status_page_renders_in_the_admin_shell(self):
        """Status page renders in the admin shell."""
        self.client.force_login(self.staff)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/staff_page.html")
        self.assertTemplateNotUsed(response, "base.html")
        self.assertContains(response, "console-staff-page")
        self.assertContains(response, "Storage status")
        self.assertContains(response, "Storage providers")
        self.assertContains(response, reverse("admin:index"))
        html = response.content.decode()
        # The public site's shell must never leak into the staff console.
        for marker in ("site-container", "site-header"):
            self.assertNotIn(marker, html)

    def test_status_page_requires_a_staff_session(self):
        """Status page requires a staff session."""
        anonymous = Client().get(self.url)
        self.assertEqual(anonymous.status_code, 302)
        self.assertIn("login", anonymous["Location"])
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self.url).status_code, 302)
