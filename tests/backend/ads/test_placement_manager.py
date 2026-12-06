"""Placement manager: scan -> list -> place -> preview -> enable/remove, all in the admin shell."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth.models import AnonymousUser, Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.ads.models import (
    AdCreative,
    AdPlacement,
    AdsSettings,
    AutoAdsScanResult,
    Campaign,
    ScanDiscovery,
    TemplateAdExclusion,
)
from apps.ads.services import placement_manager, scanner
from tests.backend.ads.test_zones import make_user

PAGE = "firmwares/library_hub.html"
DETAIL = "blog/post_detail.html"
MODEL_DETAIL = "firmwares/model_detail.html"


def scan(path: str, **extra) -> AutoAdsScanResult:
    """Return scan."""
    return AutoAdsScanResult.objects.create(
        template_path=path, template_type="page", score=Decimal(70), **extra
    )


def make_banner_creative(
    *, campaign: Campaign, name: str, image_url: str = ""
) -> AdCreative:
    """Make banner creative."""
    creative = AdCreative()
    creative.campaign = campaign
    creative.name = name
    creative.creative_type = "banner"
    creative.image_url = image_url
    creative.save()
    return creative


@override_settings(
    ALLOWED_HOSTS=["testserver", "localhost"],
    ROOT_URLCONF="app.urls",
    SECURE_SSL_REDIRECT=False,
)
class ManagerBase(TestCase):
    """Manager base used by these tests."""

    def setUp(self) -> None:
        self.manager = make_user("mgr", staff=True, perms=("change_adplacement",))
        self.manager.user_permissions.add(
            Permission.objects.get(codename="view_adplacement")
        )
        self.client.force_login(self.manager)
        scan(PAGE)
        scan(DETAIL)


class ZoneDeclarationTests(TestCase):
    """Zone declaration tests."""

    def test_zones_come_from_the_page_and_the_layouts_it_extends(self):
        """Zones come from the page and the layouts it extends."""
        home = placement_manager.declared_zones(PAGE)
        detail = placement_manager.declared_zones(DETAIL)
        model = placement_manager.declared_zones(MODEL_DETAIL)
        download = placement_manager.declared_zones("firmwares/download.html")

        self.assertLessEqual({"header", "after_content", "footer"}, home)
        self.assertLessEqual({"sidebar", "in_content", "header"}, detail)
        self.assertLessEqual({"left_rail", "right_rail"}, model)
        self.assertLessEqual({"left_rail", "right_rail"}, download)
        self.assertNotIn("sidebar", home)

    def test_unknown_or_missing_templates_declare_nothing(self):
        """Unknown or missing templates declare nothing."""
        self.assertEqual(
            placement_manager.declared_zones("nope/missing.html"), frozenset()
        )
        self.assertEqual(
            placement_manager.declared_zones("../settings.py"), frozenset()
        )

    def test_site_wide_zones_are_the_layout_zones(self):
        """Site wide zones are the layout zones."""
        self.assertEqual(
            placement_manager.site_wide_zones(),
            frozenset({"header", "after_content", "footer"}),
        )


class ScannerPathTests(TestCase):
    """Scanner path tests."""

    def test_scan_stores_forward_slash_paths_that_match_template_names(self):
        """Scan stores forward slash paths that match template names."""
        result = scanner.scan_templates_for_placements()

        self.assertEqual(result["status"], "success")
        paths = set(AutoAdsScanResult.objects.values_list("template_path", flat=True))
        self.assertIn(PAGE, paths)
        self.assertFalse([p for p in paths if "\\" in p])

    def test_scanner_ignores_internal_and_non_page_templates(self):
        """Scanner ignores internal and non page templates."""
        templates = {
            "base.html": "<html><body></body></html>",
            "blog/post_detail.html": (
                '{% extends "base.html" %}<article><div class="content">Post</div></article>'
            ),
            "shop/pricing.html": (
                '{% extends "base.html" %}<article><div class="content">Pricing</div></article>'
            ),
            "console/dashboard.html": (
                '{% extends "base.html" %}<article><div class="content">Staff</div></article>'
            ),
            "emails/receipt.html": '<article><div class="content">Email</div></article>',
            "partials/card.html": (
                '{% extends "base.html" %}<article><div class="content">Partial</div></article>'
            ),
            "components/dialog_page.html": (
                '{% extends "base.html" %}<article><div class="content">Dialog</div></article>'
            ),
            "seo/dashboard.html": (
                '{% extends "base.html" %}<article><div class="content">SEO staff</div></article>'
            ),
            "blog/admin/review.html": (
                '{% extends "base.html" %}<article><div class="content">Staff review</div></article>'
            ),
            "internal/dashboard.html": (
                '{% extends "base.html" %}<article><div class="content">Internal page</div></article>'
            ),
        }
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "templates"
            for name, contents in templates.items():
                template = root / name
                template.parent.mkdir(parents=True, exist_ok=True)
                template.write_text(contents, encoding="utf-8")

            with override_settings(BASE_DIR=temporary_directory):
                result = scanner.scan_templates_for_placements()

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["scanned"], 2)
        paths = set(AutoAdsScanResult.objects.values_list("template_path", flat=True))
        self.assertEqual(paths, {"blog/post_detail.html", "shop/pricing.html"})

    def test_scanner_counts_declared_zones_and_auto_slots_and_finds_page_rails(self):
        """Scanner counts declared zones and auto slots and finds page rails."""
        contents = (
            '{% extends "base.html" %}'
            '{% ad_zone "left_rail" %}{% ad_zone "right_rail" %}'
            '{% ad_tile tile %}<article><div class="content">Post</div></article>'
        )
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "templates"
            template = root / "firmwares" / "download.html"
            template.parent.mkdir(parents=True)
            template.write_text(contents, encoding="utf-8")

            with override_settings(BASE_DIR=temporary_directory):
                result = scanner.scan_templates_for_placements()

        self.assertEqual(result["status"], "success")
        scan_result = AutoAdsScanResult.objects.get(
            template_path="firmwares/download.html"
        )
        self.assertLessEqual(
            {"left-rail", "right-rail"}, set(scan_result.viewport_zones)
        )
        self.assertTrue(scan_result.ad_density_warning)


class ManagerAccessTests(ManagerBase):
    """Manager access tests."""

    def test_anonymous_visitors_are_sent_to_sign_in(self):
        """Anonymous visitors are sent to sign in."""
        self.client.logout()

        response = self.client.get(reverse("ads:placement_manager"))

        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])

    def test_staff_without_the_placement_permission_get_403_everywhere(self):
        """Staff without the placement permission get 403 everywhere."""
        plain = make_user("plain", staff=True)
        self.client.force_login(plain)
        for name in ("ads:placement_manager", "ads:discoveries", "ads:place_ad"):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        for name in ("ads:run_scan", "ads:test_profile"):
            with self.subTest(name):
                self.assertEqual(self.client.post(reverse(name)).status_code, 403)

    def test_changes_are_post_only(self):
        """Changes are post only."""
        for name in ("ads:run_scan", "ads:test_profile"):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 405)

    def test_state_changing_posts_need_csrf(self):
        """State changing posts need CSRF."""
        from django.test import Client

        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.manager)

        self.assertEqual(strict.post(reverse("ads:run_scan")).status_code, 403)


class ManagerPageTests(ManagerBase):
    """Manager page tests."""

    def test_renders_in_the_admin_shell_with_scanned_templates_and_zones(self):
        """Renders in the admin shell with scanned templates and zones."""
        response = self.client.get(reverse("ads:placement_manager"))
        html = response.content.decode()

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/staff_page.html")
        self.assertIn("console-staff-page", html)
        self.assertIn("build/admin/", html)
        self.assertIn(PAGE, html)
        self.assertIn("Header banner", html)

    def test_declared_zones_and_open_state_filter(self):
        """Declared zones and open state filter."""
        scan("pages/page.html")
        TemplateAdExclusion.objects.create(template_path="pages/page.html")

        open_rows = placement_manager.template_rows(state="open")
        blocked = placement_manager.template_rows(state="blocked")

        self.assertIn(PAGE, [r.path for r in open_rows])
        self.assertNotIn("pages/page.html", [r.path for r in open_rows])
        self.assertEqual([r.path for r in blocked], ["pages/page.html"])

    def test_search_and_type_filters(self):
        """Search and type filters."""
        self.assertEqual(
            [r.path for r in placement_manager.template_rows(search="post_detail")],
            [DETAIL],
        )
        self.assertEqual(placement_manager.template_rows(template_type="search"), [])

    def test_removed_placements_disappear_from_rows(self):
        """Removed placements disappear from rows."""
        placement_manager.place_ad(
            user=self.manager, template_path=PAGE, zone_code="header"
        )
        AdPlacement.objects.update(is_deleted=True)

        row = next(r for r in placement_manager.template_rows() if r.path == PAGE)

        self.assertEqual(row.placements, [])

    def test_scan_button_posts_and_redirects_with_a_result_message(self):
        """Scan button posts and redirects with a result message."""
        response = self.client.post(reverse("ads:run_scan"), follow=True)

        self.assertEqual(
            response.redirect_chain[-1][0], reverse("ads:placement_manager")
        )
        self.assertContains(response, "Scanned")

    def test_preview_link_opens_the_real_route_with_a_signed_flag(self):
        """Preview link opens the real route with a signed flag."""
        html = self.client.get(reverse("ads:placement_manager")).content.decode()

        self.assertIn("Preview with test ads", html)
        self.assertIn("ad_preview=", html)

    def test_empty_state_before_any_scan(self):
        """Empty state before any scan."""
        AutoAdsScanResult.objects.all().delete()

        response = self.client.get(reverse("ads:placement_manager"))

        self.assertContains(response, "No templates scanned yet")


class PlaceAdTests(ManagerBase):
    """Place ad tests."""

    def place(self, template: str = PAGE, **data):
        """Place."""
        payload = {"zone": "header", "device": "all", "sizes": "", **data}
        return self.client.post(
            reverse("ads:place_ad") + f"?template={template}", payload
        )

    def test_dialog_offers_only_zones_the_template_declares(self):
        """Dialog offers only zones the template declares."""
        html = self.client.get(
            reverse("ads:place_ad") + f"?template={PAGE}"
        ).content.decode()

        self.assertIn("Header banner", html)
        self.assertNotIn("Sidebar", html)
        self.assertIn("The template is not edited", html)

    def test_creates_a_draft_placement_bound_to_template_and_zone(self):
        """Creates a draft placement bound to template and zone."""
        response = self.place(sizes="728x90, 970x90", device="mobile")

        placement = AdPlacement.objects.get(template_reference=PAGE, zone="header")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(placement.is_enabled)
        self.assertEqual(placement.allowed_sizes, "728x90,970x90")
        self.assertEqual(placement.device_target, "mobile")
        self.assertEqual(placement.created_by, self.manager)

    def test_placement_actor_accepts_anonymous_and_system_actions(self):
        """Placement actor accepts anonymous and system actions."""
        placement = placement_manager.place_ad(
            user=AnonymousUser(), template_path=PAGE, zone_code="header"
        )
        self.assertIsNone(placement.created_by)
        self.assertIsNone(placement.updated_by)

        placement = placement_manager.place_ad(
            user=None, template_path=DETAIL, zone_code="header"
        )
        self.assertIsNone(placement.created_by)
        self.assertIsNone(placement.updated_by)

    def test_can_switch_on_and_attach_a_fallback_creative(self):
        """Can switch on and attach a fallback creative."""
        campaign = Campaign.objects.create(name="House")
        creative = make_banner_creative(
            campaign=campaign,
            name="B",
            image_url="https://x.example/a.png",
        )

        self.place(enable="on", fallback=str(creative.pk))

        placement = AdPlacement.objects.get(template_reference=PAGE)
        self.assertTrue(placement.is_enabled)
        self.assertEqual(placement.fallback_creative, creative)

    def test_a_zone_can_only_be_placed_once_per_template(self):
        """A zone can only be placed once per template."""
        self.place()
        response = self.place()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(AdPlacement.objects.filter(template_reference=PAGE).count(), 1)

    def test_zone_the_template_does_not_declare_is_rejected(self):
        """Zone the template does not declare is rejected."""
        with self.assertRaises(placement_manager.PlacementError):
            placement_manager.place_ad(
                user=self.manager, template_path=PAGE, zone_code="sidebar"
            )

    def test_excluded_template_and_bad_input_are_rejected(self):
        """Excluded template and bad input are rejected."""
        TemplateAdExclusion.objects.create(template_path=PAGE)
        with self.assertRaises(placement_manager.PlacementError):
            placement_manager.place_ad(
                user=self.manager, template_path=PAGE, zone_code="header"
            )
        with self.assertRaises(placement_manager.PlacementError):
            placement_manager.place_ad(
                user=self.manager, template_path=DETAIL, zone_code="nope"
            )
        with self.assertRaises(placement_manager.PlacementError):
            placement_manager.place_ad(
                user=self.manager, template_path=DETAIL, zone_code="header", sizes="big"
            )
        with self.assertRaises(placement_manager.PlacementError):
            placement_manager.place_ad(
                user=self.manager, template_path=DETAIL, zone_code="header", device="tv"
            )

    def test_site_wide_placement_for_a_layout_zone(self):
        """Site wide placement for a layout zone."""
        url = reverse("ads:place_ad")

        response = self.client.post(
            url, {"zone": "footer", "device": "all", "sizes": ""}
        )

        self.assertEqual(response.status_code, 302)
        placement = AdPlacement.objects.get(zone="footer")
        self.assertEqual(placement.template_reference, "")

    def test_links_an_existing_code_addressed_placement_with_its_creatives(self):
        """Links an existing code addressed placement with its creatives."""
        existing = AdPlacement.objects.create(
            name="Legacy", code="legacy", slug="legacy"
        )

        self.place(existing=str(existing.pk))

        existing.refresh_from_db()
        self.assertEqual((existing.template_reference, existing.zone), (PAGE, "header"))
        self.assertEqual(AdPlacement.objects.count(), 1)

    def test_names_stay_unique_after_a_removed_placement(self):
        """Names stay unique after a removed placement."""
        first = placement_manager.place_ad(
            user=self.manager, template_path=PAGE, zone_code="header"
        )
        first.soft_delete(self.manager)

        second = placement_manager.place_ad(
            user=self.manager, template_path=PAGE, zone_code="header"
        )

        self.assertNotEqual(first.slug, second.slug)


class PlacementActionTests(ManagerBase):
    """Placement action tests."""

    def setUp(self) -> None:
        super().setUp()
        self.placement = placement_manager.place_ad(
            user=self.manager, template_path=PAGE, zone_code="header"
        )

    def test_switch_on_and_off(self):
        """Switch on and off."""
        url = reverse("ads:toggle_placement", args=[self.placement.pk])

        self.client.post(url, {"action": "enable"})
        self.placement.refresh_from_db()
        self.assertTrue(self.placement.is_enabled)

        self.client.post(url, {"action": "disable"})
        self.placement.refresh_from_db()
        self.assertFalse(self.placement.is_enabled)

    def test_remove_dialog_confirms_then_soft_deletes(self):
        """Remove dialog confirms then soft deletes."""
        url = reverse("ads:remove_placement", args=[self.placement.pk])

        page = self.client.get(url)
        self.assertContains(page, "Remove this placement?")
        self.assertTrue(
            AdPlacement.objects.filter(pk=self.placement.pk, is_deleted=False).exists()
        )

        self.client.post(url)

        self.placement.refresh_from_db()
        self.assertTrue(self.placement.is_deleted)
        self.assertFalse(self.placement.is_enabled)

    def test_dialog_works_as_an_htmx_fragment(self):
        """Dialog works as an HTMX fragment."""
        url = reverse("ads:remove_placement", args=[self.placement.pk])

        response = self.client.get(url, HTTP_HX_REQUEST="true")

        self.assertContains(response, "data-console-dialog")
        self.assertNotContains(response, 'class="console-staff-page')

    def test_other_staff_cannot_toggle_or_remove(self):
        """Other staff cannot toggle or remove."""
        self.client.force_login(make_user("nobody", staff=True))

        self.assertEqual(
            self.client.post(
                reverse("ads:toggle_placement", args=[self.placement.pk])
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("ads:remove_placement", args=[self.placement.pk])
            ).status_code,
            403,
        )


class TestProfileToggleTests(ManagerBase):
    """Profile toggle tests tests."""

    def test_switching_on_marks_every_zone_for_this_session_only(self):
        """Switching on marks every zone for this session only."""
        self.client.post(reverse("ads:test_profile"), {"state": "on"})

        mine = self.client.get("/").content.decode()
        self.client.logout()
        anonymous = self.client.get("/").content.decode()

        self.assertIn("EMPTY ZONE", mine)
        self.assertNotIn("EMPTY ZONE", anonymous)

    def test_switching_off(self):
        """Switching off."""
        self.client.post(reverse("ads:test_profile"), {"state": "on"})
        self.client.post(reverse("ads:test_profile"), {"state": "off"})

        self.assertNotIn("EMPTY ZONE", self.client.get("/").content.decode())

    def test_following_the_preview_link_shows_test_ads(self):
        """Following the preview link shows test ads."""
        placement_manager.place_ad(
            user=self.manager, template_path=PAGE, zone_code="header"
        )
        html = self.client.get(reverse("ads:placement_manager")).content.decode()
        start = html.index('href="/?ad_preview=') + len('href="')
        link = html[start : html.index('"', start)].replace("&amp;", "&")

        page = self.client.get(link).content.decode()

        self.assertIn("PAUSED ZONE", page)
        self.assertIn("EMPTY ZONE", page)


class DiscoveryQueueTests(ManagerBase):
    """Discovery queue tests."""

    def setUp(self) -> None:
        super().setUp()
        self.result = AutoAdsScanResult.objects.get(template_path=DETAIL)
        self.top = self.discovery("blog-post-detail-in-article-top")
        self.mid = self.discovery("blog-post-detail-in-article-mid")
        self.side = self.discovery("blog-post-detail-sidebar-top")

    def discovery(self, code: str) -> ScanDiscovery:
        """Return discovery."""
        return ScanDiscovery.objects.create(
            scan_result=self.result,
            placement_code=code,
            placement_name=code.replace("-", " ").title(),
            zone="above-fold",
            confidence=Decimal(80),
        )

    def test_queue_lists_pending_suggestions_in_the_admin_shell(self):
        """Queue lists pending suggestions in the admin shell."""
        response = self.client.get(reverse("ads:discoveries"))

        self.assertContains(response, 'class="console-staff-page')
        self.assertContains(response, "Blog Post Detail Sidebar Top")
        self.assertContains(response, "Pending (3)")

    def test_approve_creates_a_zone_placement_with_a_forward_slash_template(self):
        """Approve creates a zone placement with a forward slash template."""
        self.client.post(reverse("ads:approve_discovery", args=[self.side.pk]))

        placement = AdPlacement.objects.get(zone="sidebar")
        self.assertEqual(placement.template_reference, DETAIL)
        self.assertEqual(
            placement_manager.declared_zones(placement.template_reference)
            & {"sidebar"},
            {"sidebar"},
        )
        self.side.refresh_from_db()
        self.assertEqual(self.side.status, "approved")
        self.assertEqual(self.side.placement, placement)

    def test_two_suggestions_for_one_zone_share_the_placement_instead_of_failing(self):
        """Two suggestions for one zone share the placement instead of failing."""
        self.client.post(reverse("ads:approve_discovery", args=[self.top.pk]))
        self.client.post(reverse("ads:approve_discovery", args=[self.mid.pk]))

        self.assertEqual(AdPlacement.objects.filter(zone="in_content").count(), 1)
        self.mid.refresh_from_db()
        self.assertEqual(self.mid.status, "approved")
        self.assertIsNotNone(self.mid.placement)

    def test_approving_twice_is_idempotent(self):
        """Approving twice is idempotent."""
        url = reverse("ads:approve_discovery", args=[self.side.pk])
        self.client.post(url)
        self.client.post(url)

        self.assertEqual(AdPlacement.objects.filter(zone="sidebar").count(), 1)

    def test_approval_rejects_a_template_that_no_longer_declares_the_zone(self):
        """Approval rejects a template that no longer declares the zone."""
        private_scan = scan("emails/receipt.html")
        discovery = ScanDiscovery.objects.create(
            scan_result=private_scan,
            placement_code="email-content-top",
            placement_name="Email content top",
            zone="above-fold",
            confidence=Decimal(80),
        )

        result = scanner.approve_discovery(discovery.pk, self.manager)

        self.assertEqual(result, {"status": "error", "reason": "zone_not_declared"})
        discovery.refresh_from_db()
        self.assertEqual(discovery.status, "pending")
        self.assertEqual(AdPlacement.objects.count(), 0)

    def test_approval_rejects_a_template_excluded_after_scanning(self):
        """Approval rejects a template excluded after scanning."""
        TemplateAdExclusion.objects.create(template_path=DETAIL)

        result = scanner.approve_discovery(self.side.pk, self.manager)

        self.assertEqual(result, {"status": "error", "reason": "template_excluded"})
        self.side.refresh_from_db()
        self.assertEqual(self.side.status, "pending")
        self.assertEqual(AdPlacement.objects.count(), 0)

    def test_bulk_reject_dialog_lists_then_rejects_only_the_selected(self):
        """Bulk reject dialog lists then rejects only the selected."""
        url = reverse("ads:reject_discoveries") + f"?id={self.top.pk}&id={self.mid.pk}"

        page = self.client.get(url)
        self.assertContains(page, "Reject 2 suggestions?")
        self.client.post(url)

        self.top.refresh_from_db()
        self.mid.refresh_from_db()
        self.side.refresh_from_db()
        self.assertEqual((self.top.status, self.mid.status), ("rejected", "rejected"))
        self.assertEqual(self.side.status, "pending")
        self.assertEqual(AdPlacement.objects.count(), 0)

    def test_bulk_approve_dialog(self):
        """Bulk approve dialog."""
        url = (
            reverse("ads:approve_discoveries") + f"?id={self.side.pk}&id={self.top.pk}"
        )

        self.client.post(url)

        self.assertEqual(
            set(AdPlacement.objects.values_list("zone", flat=True)),
            {"sidebar", "in_content"},
        )

    def test_status_filter_and_empty_state(self):
        """Status filter and empty state."""
        ScanDiscovery.objects.all().update(status="rejected")

        pending = self.client.get(reverse("ads:discoveries"))
        rejected = self.client.get(reverse("ads:discoveries") + "?status=rejected")

        self.assertContains(pending, "No suggestions are waiting")
        self.assertContains(rejected, "Blog Post Detail Sidebar Top")


class DashboardTests(ManagerBase):
    """Dashboard tests."""

    def test_staff_screens_are_served_under_the_strict_console_policy(self):
        """Staff screens are served under the strict console policy."""
        for name in ("ads:placement_manager", "ads:discoveries", "ads:place_ad"):
            with self.subTest(name):
                policy = self.client.get(reverse(name))["Content-Security-Policy"]
                self.assertNotIn("'unsafe-eval'", policy)
                self.assertNotIn(
                    "'unsafe-inline'", policy.split("script-src")[1].split(";")[0]
                )

    def test_public_pages_keep_the_strict_policy(self):
        """Public pages keep the strict policy."""
        policy = self.client.get("/")["Content-Security-Policy"]

        self.assertNotIn("'unsafe-eval'", policy)

    def test_dashboard_is_an_admin_shell_page_with_serving_checklist(self):
        """Dashboard is an admin shell page with serving checklist."""
        response = self.client.get(reverse("ads:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="console-staff-page')
        self.assertContains(response, "Why am I (not) seeing ads?")
        self.assertContains(response, "The master switch is off")
        self.assertContains(response, "Placement manager")
        self.assertNotContains(response, "container-fluid")

    def test_checklist_turns_ready_when_a_creative_serves_a_placed_zone(self):
        """Checklist turns ready when a creative serves a placed zone."""
        from apps.ads.models import PlacementAssignment

        settings_row = AdsSettings.get_solo()
        settings_row.ads_enabled = True
        settings_row.save()
        placement = placement_manager.place_ad(
            user=self.manager, template_path=PAGE, zone_code="header", enabled=True
        )
        creative = make_banner_creative(
            campaign=Campaign.objects.create(name="C"), name="B"
        )
        PlacementAssignment.objects.create(placement=placement, creative=creative)

        response = self.client.get(reverse("ads:dashboard"))

        self.assertContains(response, "1 placements have a live creative to show")
        self.assertNotContains(response, "To do")

    def test_removed_placements_are_not_listed(self):
        """Removed placements are not listed."""
        gone = placement_manager.place_ad(
            user=self.manager, template_path=PAGE, zone_code="header"
        )
        gone.soft_delete(self.manager)

        self.assertNotContains(self.client.get(reverse("ads:dashboard")), gone.name)

    def test_staff_without_placement_permission_see_no_placement_controls(self):
        """Staff without placement permission see no placement controls."""
        self.client.force_login(make_user("viewer", staff=True))

        response = self.client.get(reverse("ads:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Place ads on templates")
        self.assertNotContains(response, "Save serving settings")
        self.assertContains(response, "change ad placement")

    def test_non_staff_cannot_open_it(self):
        """Non staff cannot open it."""
        self.client.force_login(make_user("member"))

        self.assertEqual(self.client.get(reverse("ads:dashboard")).status_code, 302)

    def test_serving_controls_still_post_and_redirect(self):
        """Serving controls still post and redirect."""
        self.manager.user_permissions.add(
            Permission.objects.get(codename="change_adssettings")
        )
        response = self.client.post(
            reverse("ads:toggle_settings"),
            {"ads_enabled": "1", "ad_networks_enabled": "0"},
        )

        self.assertRedirects(
            response, reverse("ads:dashboard"), fetch_redirect_response=False
        )
        self.assertTrue(AdsSettings.get_solo().ads_enabled)
