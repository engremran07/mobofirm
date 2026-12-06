"""Django side of the staff-console crawl: seed one row per model, enumerate every URL.

Everything here touches the ORM, so it must run *before* Playwright starts (the
browser's event loop forbids ORM calls). The result is a plain list of ``Target``
values the browser side can crawl without any database access.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.apps import apps as django_apps
from django.contrib import admin
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import DatabaseError, models
from django.test import RequestFactory
from django.urls import NoReverseMatch, reverse

from apps.core.admin_dashboard import WIDGET_BY_SLUG
from tests.backend.admin.admin_model_factory import (
    CannotBuild,
    admin_pk,
    build_row,
    registered_admins,
)
from tests.url_inventory import AdminRoute, admin_routes

STANDARD_SUFFIXES = ("changelist", "add", "change", "history", "delete")
# Staff pages mounted outside the ``admin`` namespace that wear the console shell.
CURATED_STAFF_PAGES = (
    "tags:manage",
    "tags:duplicates_review",
    "tags:keyword_review",
    "comments:moderation_queue",
    "seo:dashboard",
    "seo:inventory",
    "seo:inspect",
    "seo:issues",
    "seo:links",
    "seo:guides",
    "seo:ledger",
    "seo:jobs",
    "seo:settings",
    "storage:status",
    "ads:dashboard",
    "ads:placement_manager",
    "ads:discoveries",
    "devices:device_events",
    "firmwares:requests_hub",
)
# Routes that are not a normal "open and look at it" page for a signed-in superuser.
# Each entry states why; ``mode="status"`` routes are checked without a browser audit.
EXPECTED_STATUS: dict[str, tuple[int, ...]] = {
    # These are API/resource responses, not rendered admin pages.
    "admin:jsi18n": (200,),
    "admin:shop_packagetier_credits_preview": (200,),
    "admin:firmwares_variant_model_options": (200,),
    # Endpoints that need query parameters are checked with their incomplete GET.
    "admin:autocomplete": (403,),
    # POST-only since Django 5: a GET must not sign the user out.
    "admin:logout": (405,),
    # The project login owns sign-in; a signed-in staff user is sent on to the index.
    "admin:login": (302,),
    # Redirects to the object's public URL.
    "admin:view_on_site": (302,),
    # Distribution actions mutate state, so they accept POST only.
    "admin:distribution_channel_run_queue": (405,),
    "admin:distribution_channel_test_post": (405,),
    "admin:distribution_channel_check": (405,),
    "admin:distribution_channel_job_cancel": (405,),
    "admin:distribution_channel_job_reschedule": (405,),
    "admin:distribution_channel_job_decide": (405,),
    "admin:distribution_channel_feeds_settings": (405,),
    "admin:distribution_channel_feeds_toggle": (405,),
    "admin:distribution_channel_feeds_validate": (405,),
    "admin:distribution_channel_feeds_news_step": (405,),
    "admin:distribution_channel_feeds_ping_run": (405,),
    "admin:distribution_channel_feeds_ping": (405,),
    "admin:distribution_channel_job_posted": (405,),
    "admin:distribution_channel_video_create": (405,),
    "admin:distribution_channel_video_bulk": (405,),
    "admin:distribution_channel_video_render": (405,),
    "admin:distribution_channel_video_decide": (405,),
    "admin:distribution_channel_video_schedule": (405,),
    "admin:distribution_channel_video_media": (404,),
    "admin:distribution_channel_media_library_bulk": (405,),
    "admin:distribution_channel_open_dashboard": (302,),
    "admin:distribution_channel_add_platform": (302,),
    "admin:distribution_channel_open_preview": (302,),
    "admin:bounty_bounty_expire_now": (302,),
    "admin:consent_consentdecision_open_stats": (302,),
    "admin:storage_firmwarestoragelocation_open_status": (302,),
    "admin:users_notification_open_dashboard": (302,),
    "admin:firmwares_pendingfirmware_submit_firmware": (302,),
    "admin:firmwares_brand_import_data": (302,),
    "admin:firmwares_brand_export_data": (302,),
    "admin:firmwares_chipset_import_data": (302,),
    "admin:firmwares_chipset_export_data": (302,),
    "admin:firmwares_flashingguidetemplate_import_data": (302,),
    "admin:firmwares_flashingguidetemplate_export_data": (302,),
    "admin:firmwares_flashingtool_import_data": (302,),
    "admin:firmwares_flashingtool_export_data": (302,),
    "admin:firmwares_flashingtoolcategory_import_data": (302,),
    "admin:firmwares_flashingtoolcategory_export_data": (302,),
    "admin:firmwares_model_import_data": (302,),
    "admin:firmwares_model_export_data": (302,),
    "admin:firmwares_officialfirmware_import_data": (302,),
    "admin:firmwares_officialfirmware_export_data": (302,),
    "admin:firmwares_brand_import_preview": (404,),
    "admin:firmwares_brand_import_confirm": (302,),
    "admin:firmwares_chipset_import_preview": (404,),
    "admin:firmwares_chipset_import_confirm": (302,),
    "admin:firmwares_flashingguidetemplate_import_preview": (404,),
    "admin:firmwares_flashingguidetemplate_import_confirm": (302,),
    "admin:firmwares_flashingtool_import_preview": (404,),
    "admin:firmwares_flashingtool_import_confirm": (302,),
    "admin:firmwares_flashingtoolcategory_import_preview": (404,),
    "admin:firmwares_flashingtoolcategory_import_confirm": (302,),
    "admin:firmwares_model_import_preview": (404,),
    "admin:firmwares_model_import_confirm": (302,),
    "admin:firmwares_officialfirmware_import_preview": (404,),
    "admin:firmwares_officialfirmware_import_confirm": (302,),
    # A CSV download, not a page a browser can render.
    "admin:distribution_channel_analytics_export": (200,),
}
# Named routes whose URL kwargs are not ``object_id``: route name -> (model, kwarg).
ROUTE_MODELS: dict[str, tuple[str, str]] = {
    "admin:auth_user_password_change": ("users.customuser", "id"),
    "admin:distribution_channel_check": ("distribution.channel", "pk"),
    "admin:distribution_channel_preview": ("distribution.channel", "pk"),
    "admin:distribution_channel_test_post": ("distribution.channel", "pk"),
    "admin:distribution_channel_open_preview": ("distribution.channel", "object_id"),
    "admin:distribution_channel_job_cancel": ("distribution.sharejob", "pk"),
    "admin:distribution_channel_job_decide": ("distribution.sharejob", "pk"),
    "admin:distribution_channel_job_reschedule": ("distribution.sharejob", "pk"),
    "admin:distribution_channel_job_posted": ("distribution.sharejob", "pk"),
    "admin:firmwares_catalogupdateproposal_review": (
        "firmwares.catalogupdateproposal",
        "proposal_id",
    ),
}
ROUTE_SAMPLES: dict[str, dict[str, str | int]] = {
    "admin:distribution_channel_requirements": {"kind": "telegram"},
    "admin:distribution_channel_feeds_ping": {"pk": 1, "action": "cancel"},
    "admin:distribution_channel_video_render": {"pk": 1},
    "admin:distribution_channel_video_decide": {"pk": 1, "decision": "approve"},
    "admin:distribution_channel_video_schedule": {"pk": 1},
    "admin:distribution_channel_video_media": {"pk": 1, "part": "video"},
    **{
        f"admin:firmwares_{model}_import_{step}": {"token": "crawl-invalid-token"}
        for model in (
            "brand",
            "chipset",
            "flashingguidetemplate",
            "flashingtool",
            "flashingtoolcategory",
            "model",
            "officialfirmware",
        )
        for step in ("preview", "confirm")
    },
}
FRAGMENT_MARKERS = ("<form", "dialog", "modal")


@dataclass(frozen=True)
class Target:
    """One URL to open and the outcome the console contract expects for it."""

    group: str
    label: str
    path: str
    mode: str = "page"  # page | fragment | status
    expected: tuple[int, ...] = (200,)
    needs_dialog_markup: bool = False

    @property
    def key(self) -> str:
        """Return the stable mode-and-route identifier used by crawl results."""
        return f"{self.mode}:{self.label}"


@dataclass
class World:
    """Everything the crawl needs, computed once before the browser starts."""

    targets: list[Target] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    models_seeded: int = 0
    routes_seen: int = 0

    def for_group(self, group: str) -> list[Target]:
        """Return the targets assigned to one app group."""
        return [target for target in self.targets if target.group == group]

    @property
    def groups(self) -> set[str]:
        """Return the app groups represented by the targets."""
        return {target.group for target in self.targets}


def registered_models() -> list[type[models.Model]]:
    """Return admin-registered models in deterministic label order."""
    return sorted(registered_admins(), key=lambda model: model._meta.label_lower)


def crawl_groups() -> list[str]:
    """Static group names (known at collection time, without touching the database)."""
    apps = {model._meta.app_label for model in registered_admins()}
    return sorted(apps | {"admin-core", "staff-pages"})


def _request_for(user):
    request = RequestFactory().get("/admin/")
    request.user = user
    return request


def _model_for(name: str, by_prefix: dict[str, type[models.Model]]):
    """The registered model whose ``<app>_<model>_`` prefix starts the route name."""
    key = name.removeprefix("admin:")
    matches = [prefix for prefix in by_prefix if key.startswith(f"{prefix}_")]
    if not matches:
        return None, ""
    prefix = max(matches, key=len)
    return by_prefix[prefix], key[len(prefix) + 1 :]


def build_world(user) -> World:
    """Seed representative model rows and enumerate every staff-console target."""
    world = World()
    request = _request_for(user)
    by_prefix = {
        f"{model._meta.app_label}_{model._meta.model_name}": model
        for model in registered_models()
    }
    rows: dict[type[models.Model], models.Model] = {}
    for model in registered_models():
        try:
            rows[model] = build_row(model)
        except (
            CannotBuild,
            DatabaseError,
            ValidationError,
            ValueError,
            TypeError,
            LookupError,
            AttributeError,
        ) as error:
            world.problems.append(f"cannot seed {model._meta.label}: {error!r}")
    world.models_seeded = len(rows)

    routes = admin_routes()
    world.routes_seen = len(routes)
    for route in routes:
        _add_route(world, route, by_prefix, rows, request)

    for model in rows:
        _add_extra_variants(world, model)
    _add_autocomplete(world)
    _add_curated(world)
    seen: set[str] = set()
    unique: list[Target] = []
    for target in world.targets:
        if target.key in seen:
            continue
        seen.add(target.key)
        unique.append(target)
    world.targets = sorted(unique, key=lambda target: (target.group, target.key))
    return world


def _expected_for(model, suffix: str, request, row) -> tuple[int, ...]:
    model_admin = admin.site.get_model_admin(model)
    if suffix == "add" and not model_admin.has_add_permission(request):
        return (403,)
    if (
        suffix == "delete"
        and row is not None
        and not model_admin.has_delete_permission(request, row)
    ):
        return (403,)
    return (200,)


def _add_route(world: World, route: AdminRoute, by_prefix, rows, request) -> None:
    name = route.name
    if name == "admin:console_dashboard_widget":
        _add_widgets(world)
    elif name in ROUTE_MODELS:
        _add_sampled(world, route, rows)
    elif name in ROUTE_SAMPLES or name in EXPECTED_STATUS:
        _add_explicit_route(world, route, by_prefix, rows)
    else:
        _add_standard_route(world, route, by_prefix, rows, request)


def _add_explicit_route(world: World, route: AdminRoute, by_prefix, rows) -> None:
    path = _reverse_sample(world, route, rows)
    if path is None:
        return
    model, _suffix = _model_for(route.name, by_prefix)
    group = model._meta.app_label if model else "admin-core"
    expected = EXPECTED_STATUS.get(route.name)
    world.targets.append(
        Target(
            group,
            route.name,
            path,
            "status" if expected else "page",
            expected or (200,),
        )
    )


def _add_standard_route(
    world: World, route: AdminRoute, by_prefix, rows, request
) -> None:
    name = route.name
    model, suffix = _model_for(name, by_prefix)
    group = model._meta.app_label if model else "admin-core"
    if not route.kwargs:
        path = reverse(name)
        expected = _expected_for(model, suffix, request, None) if model else (200,)
        world.targets.append(Target(group, name, path, "page", expected))
    elif route.kwargs == {"app_label"}:
        for label in sorted({m._meta.app_label for m in registered_models()}):
            world.targets.append(
                Target(
                    "admin-core",
                    f"{name}[{label}]",
                    reverse(name, kwargs={"app_label": label}),
                )
            )
    elif route.kwargs == {"object_id"} and model is not None and model in rows:
        row = rows[model]
        path = reverse(name, kwargs={"object_id": str(admin_pk(row))})
        expected = _expected_for(model, suffix, request, row)
        world.targets.append(Target(group, name, path, "page", expected))
        model_admin = admin.site.get_model_admin(model)
        action = getattr(model_admin, suffix, None)
        if getattr(action, "dialog", None):
            world.targets.append(
                Target(
                    group,
                    name,
                    path,
                    "fragment",
                    needs_dialog_markup=True,
                )
            )
    elif route.kwargs == {"object_id"} and model is not None:
        world.problems.append(f"{name}: no seeded row for {model._meta.label}")
    else:
        world.problems.append(
            f"{name}: cannot sample route kwargs {sorted(route.kwargs)} ({route.route})"
        )


def _add_widgets(world: World) -> None:
    """Each dashboard panel: inside the full shell and as its lazy HTMX fragment."""
    for slug in WIDGET_BY_SLUG:
        label = f"admin:console_dashboard_widget[{slug}]"
        path = reverse("admin:console_dashboard_widget", args=[slug])
        world.targets.append(Target("admin-core", label, path))
        world.targets.append(Target("admin-core", label, path, "fragment"))


def _add_sampled(world: World, route: AdminRoute, rows) -> None:
    model_label, kwarg = ROUTE_MODELS[route.name]
    model = django_apps.get_model(model_label)
    row = rows.get(model)
    if row is None:
        world.problems.append(f"{route.name}: no seeded row for {model._meta.label}")
        return
    path = reverse(route.name, kwargs={kwarg: admin_pk(row)})
    expected = EXPECTED_STATUS.get(route.name)
    world.targets.append(
        Target(
            model._meta.app_label,
            route.name,
            path,
            "status" if expected else "page",
            expected or (200,),
        )
    )


def _reverse_sample(world: World, route: AdminRoute, rows) -> str | None:
    if route.name in ROUTE_SAMPLES:
        return reverse(route.name, kwargs=ROUTE_SAMPLES[route.name])
    if not route.kwargs:
        return reverse(route.name)
    if route.kwargs == {"content_type_id", "object_id"}:
        for model, row in rows.items():
            content_type = ContentType.objects.get_for_model(model)
            if hasattr(row, "get_absolute_url"):
                return reverse(
                    route.name,
                    kwargs={
                        "content_type_id": content_type.pk,
                        "object_id": str(admin_pk(row)),
                    },
                )
        world.problems.append(f"{route.name}: no seeded row has get_absolute_url")
        return None
    world.problems.append(f"{route.name}: cannot sample {sorted(route.kwargs)}")
    return None


def _add_extra_variants(world: World, model) -> None:
    """Changelist partial (HX-Request) and the empty-result state of the list."""
    label = f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist"
    try:
        path = reverse(label)
    except NoReverseMatch:
        return
    group = model._meta.app_label
    world.targets.append(Target(group, label, path, "fragment"))
    query = urlencode({"q": "__no_match_for_crawl__"})
    world.targets.append(Target(group, f"{label}?empty", f"{path}?{query}", "page"))


def _add_autocomplete(world: World) -> None:
    url = reverse("admin:autocomplete")
    for model, model_admin in registered_admins().items():
        for field_name in getattr(model_admin, "autocomplete_fields", ()):
            query = urlencode(
                {
                    "app_label": model._meta.app_label,
                    "model_name": model._meta.model_name,
                    "field_name": field_name,
                    "term": "",
                }
            )
            label = f"admin:autocomplete[{model._meta.label_lower}.{field_name}]"
            world.targets.append(
                Target("admin-core", label, f"{url}?{query}", "status", (200,))
            )


def _add_curated(world: World) -> None:
    for name in CURATED_STAFF_PAGES:
        try:
            path = reverse(name)
        except NoReverseMatch:
            world.problems.append(f"{name}: curated staff page is not routable")
            continue
        world.targets.append(Target("staff-pages", name, path))
