"""
Public views for firmware browsing, detail, and download pages.

Every listing goes through ``catalog.get_public_firmware_queryset`` (active and
approved firmware only). Downloads are gated server-side: signed page token,
countdown, optional ad gate, single-use consumption and short-lived signed links.
"""

import logging
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import CharField, Count, F, Q, QuerySet, Value
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseBase,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.http import content_disposition_header
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.vary import vary_on_headers

from apps.core.search import (
    list_search_context,
    search_queryset,
    search_querysets,
)
from apps.core.search import search as engine_search
from apps.core.search.text import clean_query, score_text, tokenize
from apps.core.utils.ip import get_client_ip
from apps.core.view_counter import should_count
from apps.site_settings.services import absolute_url
from apps.users.services.rate_limit import allow_action

from . import catalog
from .access import (
    check_download_access,
    finalize_served_download,
)
from .catalog import (
    FIRMWARE_TYPE_DISPLAY,
    FIRMWARE_TYPES,
    PUBLIC_FIRMWARE_TYPES,
    get_all_firmwares_for_model,
    get_firmware_model,
    get_public_firmware_queryset,
    group_by_category,
    label_firmware,
    public_count_by_type,
    public_counts,
    total_public_firmware,
)
from .download_identity import (
    attach_identity_cookie,
    owns_token,
    resolve_identity,
    subject_of,
)
from .download_leases import MeteredFile, fail_session, redeem_link
from .download_service import (
    TokenError,
    _get_download_config,
    check_download_allowed,
    check_hotlink,
    complete_ad_gate,
    consume_download_token,
    countdown_remaining,
    create_download_token,
    generate_signed_url,
    seconds_until,
    sign_token,
    update_countdown_visibility,
    validate_download_token,
    verify_link,
    verify_signature,
)
from .driver_catalog import (
    attach_guide_resources,
    chipsets_for_model,
    chipsets_for_vendor,
    drivers_for_brand,
    drivers_for_chipset,
    drivers_for_chipset_vendor,
    drivers_for_model,
    guides_for_brand,
    guides_for_chipset,
    guides_for_chipset_vendor,
    guides_for_model,
    models_for_chipset_vendor,
    tools_for_brand,
    tools_for_chipset,
    tools_for_chipset_vendor,
    tools_for_model,
)
from .models import (
    Brand,
    Chipset,
    ChipsetVendor,
    DownloadToken,
    FirmwarePackageFormat,
    FirmwareSourceType,
    FlashingTool,
    GeneratedFlashingGuide,
    Model,
    OfficialFirmware,
    Variant,
    VerificationReport,
)
from .references import ref_kwargs
from .search_providers import (
    BRAND_FIELDS,
    CHIPSET_ANNOTATIONS,
    CHIPSET_FIELDS,
    FIRMWARE_FIELDS,
    MODEL_FIELDS,
)
from .services import storage_root
from .shortener import share_url_for
from .sources import validate_external_url
from .tracking_models import FirmwareDownloadAttempt, FirmwareLinkReport, FirmwareView

logger = logging.getLogger(__name__)

# Re-exported for callers that import them from this module.
__all__ = [
    "FIRMWARE_TYPES",
    "FIRMWARE_TYPE_DISPLAY",
    "PUBLIC_FIRMWARE_TYPES",
    "get_all_firmwares_for_model",
    "get_firmware_model",
    "get_public_firmware_queryset",
]

BRAND_MODEL_PAGE_SIZE = 24
CHIPSET_PAGE_SIZE = 48
BROWSE_PAGE_SIZE = 20
HOME_BRAND_PREVIEW_LIMIT = 60
HOME_FEATURED_BRAND_LIMIT = 12
MIN_DEVICE_QUERY = 2


# ============================================================
# Shared helpers
# ============================================================


def _published_posts(**filters):
    """Live, published blog posts matching the filters (lazy blog import)."""
    from apps.blog.models import Post, PostStatus

    return Post.objects.filter(
        status=PostStatus.PUBLISHED, publish_at__lte=timezone.now(), **filters
    )


def _automated_post(kind: str, target):
    """The live automated post for a brand, model or chipset, if any."""
    from .models import AutomatedBlogLink

    link = (
        AutomatedBlogLink.objects.select_related("post")
        .filter(kind=kind, **{kind: target})
        .first()
    )
    if link is None:
        return None
    return _published_posts(pk=link.post_id).first()


def _guides(**filters):
    """Published flashing-guide posts matching the filters."""
    from apps.blog.models import PostStatus

    return (
        GeneratedFlashingGuide.objects.filter(
            post__status=PostStatus.PUBLISHED,
            post__publish_at__lte=timezone.now(),
            **filters,
        )
        .select_related("post", "brand", "model", "template")
        .order_by("-post__published_at", "-created_at")
    )


def _guides_with_drivers(guides, limit: int):
    return attach_guide_resources(guides, limit)


def _category_summary(*conditions, **filters) -> list[tuple[str, str, int]]:
    counts = public_count_by_type(*conditions, **filters)
    return [
        (key, FIRMWARE_TYPE_DISPLAY[key], counts[key])
        for key, _cls in PUBLIC_FIRMWARE_TYPES
        if counts[key]
    ]


def _external_host(firmware) -> str:
    return (
        urlsplit(firmware.external_url).hostname or "" if firmware.is_external else ""
    )


def _share_context(
    request: HttpRequest, firmware, firmware_type: str, type_display: str
) -> dict[str, str]:
    """Canonical absolute detail URL plus title and blurb for the share component.

    The detail page is always the shared target, also from the download page, so a
    shared link never carries a download token.
    """
    path = reverse(
        "firmwares:firmware_detail",
        kwargs={"firmware_type": firmware_type, "firmware_id": firmware.pk},
    )
    device = firmware.model.display_name if firmware.model else ""
    build = firmware.build_number or firmware.original_file_name
    title = " ".join(
        part for part in (device, f"{type_display} firmware", build) if part
    )
    blurb = f"{type_display} firmware" + (f" for {device}" if device else "")
    detail_url = absolute_url(path, request)
    return {
        # An external download is shared through its short link when staff enabled one
        # (first-party /d/<code>/ and/or a provider); otherwise the detail page.
        "share_url": share_url_for(firmware, detail_url, request=request),
        "share_title": title,
        "share_text": blurb,
    }


# ============================================================
# Library Hub & Universal Search
# ============================================================


@require_GET
@vary_on_headers("HX-Request")
def library_hub(request: HttpRequest) -> HttpResponse:
    """Multi-brand firmware library hub — main landing page for browsing."""
    brands = Brand.objects.annotate(
        model_count=Count("models", filter=Q(models__is_active=True))
    ).order_by("name")
    featured_brands = brands.filter(is_featured=True)[:HOME_FEATURED_BRAND_LIMIT]
    result = search_queryset(brands, request.GET.get("q"), BRAND_FIELDS)
    brand_results = result.queryset
    brand_total = brand_results.count()

    context = {
        "brands": brand_results[:HOME_BRAND_PREVIEW_LIMIT],
        "featured_brands": featured_brands,
        **list_search_context(result, brand_total, user=request.user, kinds=("brand",)),
        "total_brands": Brand.objects.count(),
        "total_models": Model.objects.filter(is_active=True).count(),
        "total_firmwares": total_public_firmware(),
        "total_chipsets": Chipset.objects.count(),
        "latest_models": Model.objects.filter(is_active=True)
        .select_related("brand")
        .order_by("-created_at", "brand__name", "name")[:6],
    }

    if request.headers.get("HX-Request"):
        return render(request, "firmwares/fragments/brand_list.html", context)
    context["home_widgets"] = _home_widgets()
    return render(request, "firmwares/library_hub.html", context)


def _home_widgets() -> dict[str, list]:
    """Homepage blocks fed by the optional pages app (latest firmware, posts, tools)."""
    from django.apps import apps as django_apps

    from apps.core.app_service import app_enabled

    if not (django_apps.is_installed("apps.pages") and app_enabled("pages")):
        return {}
    from apps.pages import widgets

    return {
        "firmwares": widgets.latest_firmwares(limit=6),
        "posts": widgets.latest_posts(limit=4),
        "tools": widgets.latest_tools(limit=6),
    }


@require_GET
@vary_on_headers("HX-Request")
def universal_search(request: HttpRequest) -> HttpResponse:
    """Device search: names, codenames, model codes, chipsets and brands.

    Uses the shared engine (synonyms, typo tolerance, relevance order) and offers
    "did you mean" suggestions when few devices match.
    """
    query = clean_query(request.GET.get("q"))
    results: list[Model] = []
    context: dict[str, Any] = {"results": results, "query": query}
    if len(query) >= MIN_DEVICE_QUERY:
        outcome = search_queryset(
            Model.objects.filter(is_active=True).select_related("brand").distinct(),
            query,
            MODEL_FIELDS,
        )
        tokens = tokenize(query)
        results.extend(
            sorted(
                outcome.queryset.order_by("brand__name", "name")[:50],
                key=lambda device: (
                    -score_text(
                        query,
                        tokens,
                        device.name,
                        device.marketing_name,
                        device.model_code,
                        device.codename,
                        f"{device.brand.name} {device.name}",
                    )
                ),
            )
        )
        context.update(
            list_search_context(
                outcome,
                len(results),
                user=request.user,
                kinds=("model", "brand", "chipset"),
            )
        )

    if request.headers.get("HX-Request"):
        return render(request, "firmwares/fragments/search_results.html", context)
    return render(request, "firmwares/search.html", context)


# ============================================================
# Browse / list views
# ============================================================


def _filtered_firmware_queryset(model_class, *, brand_slug, chipset, package_format):
    queryset = get_public_firmware_queryset(model_class)
    if brand_slug:
        queryset = queryset.filter(brand__slug=brand_slug)
    if chipset:
        queryset = queryset.filter(
            Q(chipset__icontains=chipset)
            | Q(model__chipset_ref__slug=chipset)
            | Q(variant__chipset_ref__slug=chipset)
        )
    if package_format:
        queryset = queryset.filter(package_format=package_format)
    return queryset


def _paginate_firmware(querysets: dict, page_number):
    """Paginate across firmware tables in the database, newest first."""
    paginator_source: QuerySet[Any] | None = None
    for key, queryset in querysets.items():
        keyed = (
            queryset.order_by()
            .annotate(fw_type=Value(key, output_field=CharField()))
            .values_list("id", "created_at", "fw_type")
        )
        paginator_source = (
            keyed
            if paginator_source is None
            else paginator_source.union(keyed, all=True)
        )
    if paginator_source is None:
        raise ValueError("At least one firmware queryset is required.")
    paginator = Paginator(
        paginator_source.order_by("-created_at", "id"), BROWSE_PAGE_SIZE
    )
    page = paginator.get_page(page_number)
    rows = list(page.object_list)
    wanted: dict[str, list] = defaultdict(list)
    for firmware_id, _created, key in rows:
        wanted[key].append(firmware_id)
    objects = {}
    for key, ids in wanted.items():
        queryset = (
            FIRMWARE_TYPES[key]
            .objects.filter(pk__in=ids)
            .select_related("brand", "model", "variant")
        )
        for firmware in queryset:
            objects[(key, firmware.pk)] = label_firmware(firmware, key)
    page.object_list = [
        objects[(key, firmware_id)]
        for firmware_id, _created, key in rows
        if (key, firmware_id) in objects
    ]
    return page


@require_GET
@vary_on_headers("HX-Request")
def firmware_browse(request: HttpRequest) -> HttpResponse:
    """Main firmware browsing page with filters.

    ``q`` is answered by the shared search engine across every classification;
    HTMX requests (per keystroke or filter change) get the table fragment only.
    """
    brand_slug = request.GET.get("brand")
    firmware_type = request.GET.get("type", "all")
    chipset = request.GET.get("chipset")
    package_format = request.GET.get("package_format", "")
    if package_format not in dict(FirmwarePackageFormat.choices):
        package_format = ""

    filters = {
        "brand_slug": brand_slug,
        "chipset": chipset,
        "package_format": package_format,
    }
    if firmware_type == "all" or not firmware_type:
        type_keys = [key for key, _cls in PUBLIC_FIRMWARE_TYPES]
    else:
        model_class = get_firmware_model(firmware_type)
        if not model_class:
            raise Http404("Invalid firmware type")
        type_keys = [catalog.TYPE_KEY_BY_CLASS[model_class]]
    outcome = search_querysets(
        {
            key: _filtered_firmware_queryset(FIRMWARE_TYPES[key], **filters)
            for key in type_keys
        },
        request.GET.get("q"),
        FIRMWARE_FIELDS,
    )
    firmwares = _paginate_firmware(outcome.querysets, request.GET.get("page", 1))
    search = list_search_context(outcome, firmwares.paginator.count, user=request.user)

    chipsets = (
        Chipset.objects.select_related("vendor")
        .annotate(model_total=Count("models", distinct=True))
        .filter(model_total__gt=0)
        .order_by("vendor__name", "name")
    )
    context = {
        "firmwares": firmwares,
        "brands": Brand.objects.all().order_by("name"),
        "chipsets": chipsets,
        "selected_brand": brand_slug,
        "selected_type": firmware_type,
        "selected_chipset": chipset,
        "selected_package_format": package_format,
        **search,
        "firmware_types": [
            ("all", "All Types"),
            *[
                (value, FIRMWARE_TYPE_DISPLAY[value])
                for value, _ in PUBLIC_FIRMWARE_TYPES
            ],
        ],
        "package_formats": [
            ("", "All formats"),
            *FirmwarePackageFormat.choices,
        ],
    }
    if request.headers.get("HX-Request"):
        return render(request, "firmwares/fragments/firmware_table.html", context)
    return render(request, "firmwares/browse.html", context)


@require_GET
@vary_on_headers("HX-Request")
def brand_list(request: HttpRequest) -> HttpResponse:
    """List all brands grouped by alphabet; ``q`` filters through the shared engine."""
    all_brands = Brand.objects.annotate(
        model_count=Count("models", filter=Q(models__is_active=True))
    ).order_by("name")
    result = search_queryset(all_brands, request.GET.get("q"), BRAND_FIELDS)
    brands = list(result.queryset)
    firmware_counts = public_counts("brand_id")
    total_firmwares = 0
    brands_by_letter: dict[str, list] = defaultdict(list)
    for brand in brands:
        brand.firmware_count = firmware_counts.get(brand.pk, 0)
        total_firmwares += brand.firmware_count
        letter = brand.name[:1].upper() if brand.name else "#"
        brands_by_letter[letter if letter.isalpha() else "#"].append(brand)

    letters = sorted(letter for letter in brands_by_letter if letter != "#")
    if "#" in brands_by_letter:
        letters.append("#")
    context = {
        "brands": brands,
        "grouped_brands": [(letter, brands_by_letter[letter]) for letter in letters],
        "alphabet": letters,
        "total_firmwares": total_firmwares,
        "total_models": Model.objects.filter(is_active=True).count(),
        "total_brands": all_brands.count(),
        **list_search_context(
            result, len(brands), user=request.user, kinds=("brand", "chipset")
        ),
    }
    if request.headers.get("HX-Request"):
        return render(request, "firmwares/fragments/brand_groups.html", context)
    return render(request, "firmwares/brand_list.html", context)


@require_GET
@vary_on_headers("HX-Request")
def brand_detail(request: HttpRequest, slug: str) -> HttpResponse:
    """Brand page: logo, categories, chipsets, tools, guides, blog links, models.

    ``q`` filters the model list through the shared engine; HTMX requests receive
    just the model cards.
    """
    brand = get_object_or_404(Brand, slug=slug)
    all_models = Model.objects.filter(brand=brand, is_active=True).select_related(
        "chipset_ref__vendor"
    )
    result = search_queryset(all_models, request.GET.get("q"), MODEL_FIELDS)
    paginator = Paginator(result.queryset.order_by("name"), BRAND_MODEL_PAGE_SIZE)
    models_page = paginator.get_page(request.GET.get("page"))
    model_counts = public_counts("model_id", brand=brand)
    for model in models_page:
        model.firmware_count = model_counts.get(model.pk, 0)
    search = list_search_context(
        result,
        paginator.count,
        user=request.user,
        kinds=("model", "chipset", "firmware_type"),
    )
    if request.headers.get("HX-Request"):
        return render(
            request,
            "firmwares/fragments/model_cards.html",
            {"brand": brand, "models": models_page, **search},
        )

    brand_filter = Q(models__brand=brand, models__is_active=True) | Q(
        variants__model__brand=brand,
        variants__model__is_active=True,
        variants__is_active=True,
    )
    chipsets = list(
        Chipset.objects.filter(brand_filter)
        .select_related("vendor")
        .annotate(
            model_total=Count(
                "models",
                filter=Q(models__brand=brand, models__is_active=True),
                distinct=True,
            )
            + Count(
                "variants",
                filter=Q(
                    variants__model__brand=brand,
                    variants__model__is_active=True,
                    variants__is_active=True,
                ),
                distinct=True,
            )
        )
        .order_by("vendor__name", "name")[:24]
    )
    categories = _category_summary(brand=brand)
    context = {
        "brand": brand,
        "logo_src": (
            brand.logo_upload.url
            if brand.logo_upload
            else brand.logo_url
            if brand.logo_url.startswith("/")
            else ""
        ),
        "models": models_page,
        "model_total": all_models.count() if result.is_active else paginator.count,
        **search,
        "total_firmwares": sum(count for _k, _l, count in categories),
        "categories": categories,
        "chipsets": chipsets,
        "tools": list(tools_for_brand(brand)[:12]),
        "drivers": drivers_for_brand(brand)[:6],
        "guides": _guides_with_drivers(_guides(brand=brand), 6),
        "brand_post": _automated_post("brand", brand),
        "blog_posts": _published_posts(firmware_brand=brand).order_by("-published_at")[
            :6
        ],
        "other_brands": Brand.objects.exclude(pk=brand.pk).order_by("name")[:12],
    }
    return render(request, "firmwares/brand_detail.html", context)


@require_GET
@vary_on_headers("HX-Request")
def chipset_list(request: HttpRequest) -> HttpResponse:
    """All chipsets with the number of device models that use them.

    ``q`` goes through the shared search engine (name, vendor, family, aliases and
    code names such as MT6985, typo tolerant); ``vendor`` narrows the list. HTMX
    requests receive only the results fragment.
    """
    vendor = request.GET.get("vendor", "").strip()
    base = Chipset.objects.select_related("vendor")
    if vendor:
        from .chipsets import canonical_vendor

        base = base.filter(vendor__name=canonical_vendor(vendor) or vendor)
    result = search_queryset(
        base,
        request.GET.get("q"),
        CHIPSET_FIELDS,
        annotations=CHIPSET_ANNOTATIONS,
    )
    chipsets = result.queryset.annotate(
        model_total=Count("models", filter=Q(models__is_active=True), distinct=True)
    ).order_by("vendor__name", "name")
    paginator = Paginator(chipsets, CHIPSET_PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page"))
    context = {
        "chipsets": page,
        "total_chipsets": paginator.count,
        "selected_vendor": vendor,
        "vendors": list(
            ChipsetVendor.objects.order_by("name")
            .values_list("name", flat=True)
            .distinct()
        ),
        **list_search_context(
            result, paginator.count, user=request.user, kinds=("chipset", "brand")
        ),
    }
    if request.headers.get("HX-Request"):
        return render(request, "firmwares/fragments/chipset_results.html", context)
    return render(request, "firmwares/chipset_list.html", context)


@require_GET
def chipset_vendor_detail(request: HttpRequest, slug: str) -> HttpResponse:
    """Show the catalog graph derived from one canonical chipset vendor."""
    vendor = get_object_or_404(ChipsetVendor.objects.filter(is_active=True), slug=slug)
    vendor_filter = Q(model__chipset_ref__vendor=vendor) | Q(
        variant__chipset_ref__vendor=vendor
    )
    categories = _category_summary(vendor_filter)
    firmware_rows = catalog.get_public_firmwares(vendor_filter)
    models = models_for_chipset_vendor(vendor)
    model_page = Paginator(models, BRAND_MODEL_PAGE_SIZE).get_page(
        request.GET.get("page")
    )
    model_counts = public_counts("model_id", vendor_filter)
    for model in model_page:
        model.firmware_count = model_counts.get(model.pk, 0)
    vendor_variants = (
        Variant.objects.filter(
            model__in=model_page.object_list,
            chipset_ref__vendor=vendor,
            is_active=True,
        )
        .select_related("model__brand", "chipset_ref__vendor")
        .order_by("model__brand__name", "model__name", "name")
    )

    brand_ids = Brand.objects.filter(
        Q(models__chipset_ref__vendor=vendor, models__is_active=True)
        | Q(
            models__variants__chipset_ref__vendor=vendor,
            models__variants__is_active=True,
            models__is_active=True,
        )
    ).values("pk")
    blog_posts = (
        _published_posts()
        .filter(
            Q(firmware_automation_link__chipset__vendor=vendor)
            | Q(firmware_model__chipset_ref__vendor=vendor)
            | Q(firmware_model__variants__chipset_ref__vendor=vendor)
            | Q(firmware_brand_id__in=brand_ids)
        )
        .distinct()
        .order_by("-published_at", "-created_at")[:8]
    )
    context = {
        "vendor": vendor,
        "chipsets": chipsets_for_vendor(vendor).order_by("family", "name"),
        "models": model_page,
        "model_total": model_page.paginator.count,
        "variants": vendor_variants,
        "model_counts": model_counts,
        "brands": Brand.objects.filter(models__in=models)
        .distinct()
        .order_by("name")[:24],
        "drivers": drivers_for_chipset_vendor(vendor)[:12],
        "tools": tools_for_chipset_vendor(vendor)[:12],
        "guides": attach_guide_resources(guides_for_chipset_vendor(vendor), 8),
        "categories": categories,
        "total_firmwares": sum(count for _key, _label, count in categories),
        "firmware_groups": group_by_category(firmware_rows[:12]),
        "firmware_total": len(firmware_rows),
        "blog_posts": blog_posts,
    }
    return render(request, "firmwares/chipset_vendor_detail.html", context)


@require_GET
@vary_on_headers("HX-Request")
def chipset_detail(request: HttpRequest, slug: str) -> HttpResponse:
    """Chipset page: devices using it, firmware categories, tools and guides.

    ``q`` filters the device list through the shared engine; HTMX requests
    receive just the device cards.
    """
    chipset = get_object_or_404(Chipset.objects.select_related("vendor"), slug=slug)
    all_models = (
        Model.objects.filter(
            Q(chipset_ref=chipset) | Q(variants__chipset_ref=chipset), is_active=True
        )
        .select_related("brand")
        .distinct()
    )
    result = search_queryset(all_models, request.GET.get("q"), MODEL_FIELDS)
    paginator = Paginator(
        result.queryset.order_by("brand__name", "name"), BRAND_MODEL_PAGE_SIZE
    )
    models_page = paginator.get_page(request.GET.get("page"))
    model_counts = public_counts("model_id", catalog.chipset_filter(chipset))
    for model in models_page:
        model.firmware_count = model_counts.get(model.pk, 0)
    search = list_search_context(
        result,
        paginator.count,
        user=request.user,
        kinds=("model", "brand", "firmware_type"),
    )
    if request.headers.get("HX-Request"):
        return render(
            request,
            "firmwares/fragments/model_cards.html",
            {"chipset": chipset, "models": models_page, "show_brand": True, **search},
        )

    chipset_filter = catalog.chipset_filter(chipset)
    categories = _category_summary(chipset_filter)
    context = {
        "chipset": chipset,
        "models": models_page,
        "show_brand": True,
        "model_total": all_models.count() if result.is_active else paginator.count,
        **search,
        "categories": categories,
        "total_firmwares": sum(count for _k, _l, count in categories),
        "tools": list(tools_for_chipset(chipset)[:12]),
        "drivers": drivers_for_chipset(chipset)[:6],
        "guides": _guides_with_drivers(guides_for_chipset(chipset), 6),
        "chipset_post": _automated_post("chipset", chipset),
        "brands": Brand.objects.filter(
            Q(models__chipset_ref=chipset) | Q(models__variants__chipset_ref=chipset)
        )
        .distinct()
        .order_by("name"),
        "related_chipsets": Chipset.objects.filter(vendor=chipset.vendor)
        .select_related("vendor")
        .exclude(pk=chipset.pk)
        .order_by("name")[:12],
    }
    return render(request, "firmwares/chipset_detail.html", context)


def _model_specifications(model: Model) -> list[tuple[str, str]]:
    def join(values) -> str:
        return ", ".join(str(value) for value in values) if values else ""

    return [
        ("Marketing name", model.marketing_name),
        ("Also known as", model.also_known_as),
        ("Model codes", model.all_model_codes_display),
        ("CPU", model.cpu),
        ("GPU", model.gpu),
        ("Network", model.network_technology),
        ("RAM options", join(model.ram_options)),
        ("Storage options", join(model.storage_options)),
        ("Colors", join(model.colors)),
        ("Dimensions", model.dimensions),
        ("Weight", model.weight),
    ]


@require_GET
def model_detail(
    request: HttpRequest, brand_slug: str, model_slug: str
) -> HttpResponse:
    """Model detail page with all firmwares."""
    brand = get_object_or_404(Brand, slug=brand_slug)
    model = get_object_or_404(
        Model.objects.select_related("chipset_ref"), brand=brand, slug=model_slug
    )
    variants = (
        Variant.objects.filter(model=model, is_active=True)
        .select_related("chipset_ref__vendor")
        .order_by("name")
    )
    firmwares = get_all_firmwares_for_model(model)
    for firmware in firmwares:
        firmware.file_size_display = catalog.format_file_size(firmware.file_size)

    chipset_list_ = list(chipsets_for_model(model))

    context = {
        "brand": brand,
        "model": model,
        "variants": variants,
        "firmwares": firmwares,
        "firmware_groups": group_by_category(firmwares),
        "total_firmwares": len(firmwares),
        "firmware_types": sorted({fw.firmware_type for fw in firmwares}),
        "model_specifications": _model_specifications(model),
        "chipsets": chipset_list_,
        "tools": tools_for_model(model)[:6],
        "drivers": drivers_for_model(model)[:6],
        "guides": _guides_with_drivers(guides_for_model(model), 4),
        "model_post": _automated_post("model", model),
    }
    return render(request, "firmwares/model_detail.html", context)


# ============================================================
# Firmware Detail View
# ============================================================


def _format_tool(firmware):
    """The seeded flashing tool that matches the firmware's package format, if any."""
    spec = firmware.package_format_tool
    if spec is None:
        return None
    return FlashingTool.objects.filter(slug=spec.slug, is_active=True).first()


@require_GET
def firmware_detail(
    request: HttpRequest, firmware_type: str, firmware_id: str
) -> HttpResponse:
    """Firmware detail page."""
    model_class = get_firmware_model(firmware_type)
    if not model_class:
        raise Http404("Invalid firmware type")

    firmware = get_object_or_404(
        get_public_firmware_queryset(model_class).select_related(
            "brand",
            "model__chipset_ref__vendor",
            "variant__model__brand",
            "variant__chipset_ref__vendor",
            "uploader",
        ),
        id=firmware_id,
    )
    if should_count(request, firmware_type, firmware.id):
        model_class.objects.filter(id=firmware_id).update(
            view_count=F("view_count") + 1
        )
        firmware.view_count += 1
        FirmwareView.log_view(
            firmware,
            user=request.user if request.user.is_authenticated else None,
            session_key=request.session.session_key or "",
            request=request,
        )

    related_firmwares = []
    related_blog_posts = []
    related_model = firmware.model or (
        firmware.variant.model if firmware.variant_id else None
    )
    if related_model is not None:
        related_firmwares = [
            f
            for f in get_all_firmwares_for_model(related_model)
            if str(f.id) != str(firmware_id)
        ][:8]
        related_blog_posts = list(
            _published_posts(firmware_model=related_model).order_by("-created_at")[:4]
        )
    elif firmware.brand_id:
        related_blog_posts = list(
            _published_posts(firmware_brand=firmware.brand).order_by("-created_at")[:4]
        )

    firmware_type_content = ContentType.objects.get_for_model(
        firmware, for_concrete_model=False
    )
    report_target = Q(content_type=firmware_type_content, object_id=firmware.pk)
    if isinstance(firmware, OfficialFirmware):
        report_target |= Q(firmware=firmware)
    verification_reports = list(
        VerificationReport.objects.filter(status=VerificationReport.Status.PUBLISHED)
        .filter(report_target)
        .order_by("-created_at")[:5]
    )
    firmware_chipsets = (
        list(chipsets_for_model(related_model)) if related_model is not None else []
    )
    firmware_variants = (
        list(
            related_model.variants.filter(is_active=True)
            .select_related("chipset_ref__vendor")
            .order_by("name")[:24]
        )
        if related_model is not None
        else []
    )
    firmware_tools = (
        list(tools_for_model(related_model)[:8])
        if related_model is not None
        else list(tools_for_brand(firmware.brand)[:8])
        if firmware.brand_id
        else []
    )
    format_tool = _format_tool(firmware)
    if format_tool is not None and format_tool not in firmware_tools:
        firmware_tools.insert(0, format_tool)
    firmware_guides = (
        _guides_with_drivers(guides_for_model(related_model), 6)
        if related_model is not None
        else _guides_with_drivers(guides_for_brand(firmware.brand), 6)
        if firmware.brand_id
        else []
    )
    firmware_drivers = (
        drivers_for_model(related_model)[:6]
        if related_model is not None
        else drivers_for_brand(firmware.brand)[:6]
        if firmware.brand_id
        else []
    )
    firmware_chipset_vendors = sorted(
        {chipset.vendor for chipset in firmware_chipsets},
        key=lambda vendor: vendor.name.casefold(),
    )

    context = {
        "firmware": firmware,
        "related_model": related_model,
        "firmware_chipsets": firmware_chipsets,
        "firmware_variants": firmware_variants,
        "firmware_chipset_vendors": firmware_chipset_vendors,
        "firmware_tools": firmware_tools,
        "firmware_guides": firmware_guides,
        "firmware_type": firmware_type,
        "firmware_type_display": FIRMWARE_TYPE_DISPLAY.get(
            firmware_type, firmware_type
        ),
        "related_firmwares": related_firmwares,
        "related_blog_posts": related_blog_posts,
        "verification_reports": verification_reports,
        "firmware_drivers": firmware_drivers,
        "file_size_display": catalog.format_file_size(firmware.file_size),
        "external_host": _external_host(firmware),
        "format_tool": format_tool,
        "access": check_download_access(request.user, firmware),
        "changelog": (firmware.metadata or {}).get("changelog", ""),
        "login_url": f"{reverse('users:account_login')}?next={quote(request.path)}",
        **_share_context(
            request,
            firmware,
            firmware_type,
            FIRMWARE_TYPE_DISPLAY.get(firmware_type, firmware_type),
        ),
    }
    return render(request, "firmwares/firmware_detail.html", context)


@require_POST
@csrf_protect
def report_external_firmware_link(
    request: HttpRequest, firmware_type: str, firmware_id: str
) -> HttpResponse:
    """Record a bounded user report without probing or fetching the external URL."""
    model_class = get_firmware_model(firmware_type)
    if model_class is None:
        raise Http404("Invalid firmware type")
    firmware = get_object_or_404(
        get_public_firmware_queryset(model_class).filter(
            source_type=FirmwareSourceType.EXTERNAL
        ),
        id=firmware_id,
    )
    reason = request.POST.get("reason", "")
    details = request.POST.get("details", "").strip()
    report_url = reverse(
        "firmwares:firmware_detail",
        kwargs={"firmware_type": firmware_type, "firmware_id": firmware.pk},
    )
    if reason not in FirmwareLinkReport.Reason.values or len(details) > 1000:
        messages.error(
            request, "Choose a report reason and keep details under 1,000 characters."
        )
        return redirect(report_url)

    identity = (
        str(request.user.pk)
        if request.user.is_authenticated
        else get_client_ip(request) or request.session.session_key or ""
    )
    rate_key = (
        "firmwares:broken_link:"
        + salted_hmac(
            "firmwares.broken-link-report.v1", identity, algorithm="sha256"
        ).hexdigest()
        if identity
        else ""
    )
    if not allow_action(rate_key, max_attempts=5, window_seconds=3600, fail_open=False):
        messages.error(
            request,
            "Your report could not be submitted right now. Please try again later.",
        )
        return redirect(report_url)

    reporter = request.user if request.user.is_authenticated else None
    reference = ref_kwargs(firmware)
    if (
        reporter is not None
        and FirmwareLinkReport.objects.filter(
            **reference,
            reporter=reporter,
            status=FirmwareLinkReport.Status.OPEN,
        ).exists()
    ):
        messages.info(request, "You already have an open report for this download.")
        return redirect(report_url)

    FirmwareLinkReport.objects.create(
        **reference,
        firmware_name=firmware.original_file_name[:255],
        reporter=reporter,
        reason=reason,
        details=details,
    )
    messages.success(
        request, "Thank you. The external download report was sent for review."
    )
    return redirect(report_url)


# ============================================================
# Download Views
# ============================================================


def _download_redirect(firmware_type: str, firmware_id) -> HttpResponse:
    return redirect(
        "firmwares:firmware_download",
        firmware_type=firmware_type,
        firmware_id=firmware_id,
    )


def resolve_stored_path(firmware) -> Path | None:
    """Absolute path of a stored firmware file, confined to FIRMWARE_STORAGE_ROOT."""
    if firmware.is_external or not firmware.stored_file_path:
        return None
    root = storage_root().resolve()
    candidate = Path(firmware.stored_file_path)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root) or not resolved.is_file():
        return None
    return resolved


def _file_available(firmware) -> bool:
    if firmware.is_external:
        try:
            validate_external_url(firmware.external_url)
        except ValidationError:
            return False
        return True
    return resolve_stored_path(firmware) is not None


@require_GET
def firmware_download(
    request: HttpRequest, firmware_type: str, firmware_id: str
) -> HttpResponse:
    """Firmware download page: server-side countdown and optional ad gate."""
    model_class = get_firmware_model(firmware_type)
    if not model_class:
        raise Http404("Invalid firmware type")

    firmware = get_object_or_404(
        get_public_firmware_queryset(model_class).select_related(
            "brand",
            "model",
            "variant",
            "model__chipset_ref",
            "variant__chipset_ref",
        ),
        id=firmware_id,
    )

    if check_hotlink(request):
        raise Http404("Direct linking is not allowed.")

    config = _get_download_config()
    allowed, reason = check_download_allowed(request, firmware)
    if not allowed:
        messages.error(request, reason)
        return redirect(
            "firmwares:firmware_detail",
            firmware_type=firmware_type,
            firmware_id=firmware_id,
        )

    token_identity = resolve_identity(request)
    try:
        token = create_download_token(firmware, request, token_identity)
    except TokenError:
        messages.error(
            request, "Too many download requests from your network. Try again later."
        )
        return redirect(
            "firmwares:firmware_detail",
            firmware_type=firmware_type,
            firmware_id=firmware_id,
        )
    remaining = countdown_remaining(token)
    ad_required = token.ad_gate_required and not token.ad_gate_completed
    ad_remaining = seconds_until(token, config["ad_gate_seconds"]) if ad_required else 0
    can_start = not remaining and not ad_required
    driver_chipset = getattr(firmware.variant, "chipset_ref", None) or getattr(
        firmware.model, "chipset_ref", None
    )
    driver_filters: dict[str, str] = {}
    if firmware.brand_id:
        driver_filters["brand"] = firmware.brand.slug
    if driver_chipset is not None:
        driver_filters["chipset"] = driver_chipset.slug
    driver_directory_url = reverse("firmwares:driver_directory")
    if driver_filters:
        driver_directory_url = f"{driver_directory_url}?{urlencode(driver_filters)}"

    context = {
        "firmware": firmware,
        "firmware_type": firmware_type,
        "firmware_type_display": FIRMWARE_TYPE_DISPLAY.get(
            firmware_type, firmware_type
        ),
        "file_size_display": catalog.format_file_size(firmware.file_size),
        "download_token": token.token,
        "download_signature": sign_token(token.token),
        "download_timer_url": reverse(
            "firmwares:firmware_download_timer",
            kwargs={"firmware_type": firmware_type, "firmware_id": firmware.pk},
        ),
        "driver_directory_url": driver_directory_url,
        "countdown_seconds": config["countdown_seconds"],
        "remaining_seconds": remaining,
        "ad_required": ad_required,
        "ad_remaining_seconds": ad_remaining,
        "ad_gate_seconds": config["ad_gate_seconds"],
        "can_start": can_start,
        "external_host": _external_host(firmware),
        "gate_enabled": config["gate_enabled"],
        **_share_context(
            request,
            firmware,
            firmware_type,
            FIRMWARE_TYPE_DISPLAY.get(firmware_type, firmware_type),
        ),
    }
    response = render(request, "firmwares/download.html", context)
    attach_identity_cookie(response, request, token_identity)
    return response


@csrf_protect
@require_POST
def firmware_download_timer(
    request: HttpRequest, firmware_type: str, firmware_id: str
) -> HttpResponse:
    """Record whether the signed download page is visible and return server time."""
    model_class = get_firmware_model(firmware_type)
    if not model_class:
        raise Http404("Invalid firmware type")
    firmware = get_object_or_404(
        get_public_firmware_queryset(model_class), id=firmware_id
    )
    token_str = request.POST.get("token", "")
    signature = request.POST.get("sig", "")
    visible_value = request.POST.get("visible", "")
    if (
        not token_str
        or not verify_signature(token_str, signature)
        or visible_value not in {"true", "false"}
    ):
        return JsonResponse(
            {"ok": False, "error": "Invalid timer request."}, status=400
        )

    try:
        token = update_countdown_visibility(
            token_str,
            firmware,
            resolve_identity(request),
            visible=visible_value == "true",
        )
    except TokenError as error:
        status_code = 403 if error.code == "invalid" else 410
        return JsonResponse(
            {"ok": False, "error": "Download token is unavailable."}, status=status_code
        )

    config = _get_download_config()
    remaining = countdown_remaining(token)
    ad_required = token.ad_gate_required and not token.ad_gate_completed
    ad_remaining = seconds_until(token, config["ad_gate_seconds"]) if ad_required else 0
    return JsonResponse(
        {
            "ok": True,
            "remaining_seconds": remaining,
            "ad_required": ad_required,
            "ad_remaining_seconds": ad_remaining,
            "can_start": not remaining and not ad_required,
        }
    )


@require_POST
def firmware_download_start(
    request: HttpRequest, firmware_type: str, firmware_id: str
) -> HttpResponse:
    """Consume the single-use token and send the browser to the file."""
    model_class = get_firmware_model(firmware_type)
    if not model_class:
        raise Http404("Invalid firmware type")

    firmware = get_object_or_404(
        get_public_firmware_queryset(model_class), id=firmware_id
    )

    token_str = request.POST.get("token", "")
    sig = request.POST.get("sig", "")
    if not token_str or not sig:
        messages.error(request, "Invalid download link. Please try again.")
        return _download_redirect(firmware_type, firmware_id)
    if not verify_signature(token_str, sig):
        messages.error(request, "Download link signature is invalid.")
        return _download_redirect(firmware_type, firmware_id)

    if not _file_available(firmware):
        messages.error(request, "File not available for download.")
        return redirect(
            "firmwares:firmware_detail",
            firmware_type=firmware_type,
            firmware_id=firmware_id,
        )

    decision = check_download_access(request.user, firmware)
    if not decision.allowed:
        messages.error(request, decision.reason)
        return redirect(
            "firmwares:firmware_detail",
            firmware_type=firmware_type,
            firmware_id=firmware_id,
        )

    try:
        token = consume_download_token(
            token_str, firmware, request, resolve_identity(request)
        )
    except TokenError as error:
        if error.code == "countdown":
            messages.error(
                request,
                f"Please wait {error.wait_seconds} more seconds before starting.",
            )
        elif error.code == "adgate":
            messages.error(request, "Please complete the ad gate first.")
        elif error.code == "concurrent":
            messages.error(request, error.message)
        elif error.code in {"external_limit", "quota"}:
            messages.error(request, error.message)
            return redirect(
                "firmwares:firmware_detail",
                firmware_type=firmware_type,
                firmware_id=firmware_id,
            )
        elif error.code == "invalid":
            messages.error(
                request,
                "Invalid download token for this firmware. "
                "Cookies must be enabled to download without an account.",
            )
        else:
            messages.error(request, "Download link has expired. Please try again.")
        return _download_redirect(firmware_type, firmware_id)

    model_class.objects.filter(id=firmware_id).update(
        download_count=F("download_count") + 1
    )
    logger.info(
        "Firmware download: %s by %s (token=%s)",
        firmware.original_file_name,
        request.user if request.user.is_authenticated else "anonymous",
        token_str[:10],
    )

    if firmware.is_external:
        if not firmware.external_url:
            raise Http404("Firmware has no external download link")
        return redirect(firmware.external_url)
    signed_url = generate_signed_url(firmware, token)
    if signed_url is None:
        raise Http404("File not available for download")
    return redirect(signed_url)


@require_POST
def firmware_ad_gate_complete(
    request: HttpRequest, firmware_type: str, firmware_id: str
) -> HttpResponse:
    """Mark the ad gate complete for a token (JSON for XHR, redirect for forms)."""
    wants_json = "application/json" in request.headers.get("Accept", "") or bool(
        request.headers.get("HX-Request")
    )
    token_str = request.POST.get("token", "")
    sig = request.POST.get("sig", "")

    def fail(message: str, status: int = 400) -> HttpResponse:
        if wants_json:
            return JsonResponse({"ok": False, "error": message}, status=status)
        messages.error(request, message)
        return _download_redirect(firmware_type, firmware_id)

    if not token_str or not sig or not verify_signature(token_str, sig):
        return fail("Invalid token")
    token = validate_download_token(token_str)
    if not token:
        return fail("Token expired")
    if not owns_token(resolve_identity(request), token):
        return fail("Invalid token")

    if not complete_ad_gate(token):
        return fail("The ad gate has not run for long enough yet.")
    if wants_json:
        return JsonResponse({"ok": True})
    return _download_redirect(firmware_type, firmware_id)


def _serve_response(
    path: Path, filename: str, session_id: int, size_bytes: int
) -> HttpResponseBase:
    """The file response: nginx streams it in production, Django meters it in DEBUG."""
    if not getattr(settings, "DEBUG", True):
        prefix = getattr(settings, "FIRMWARE_X_ACCEL_PREFIX", "/protected-firmware/")
        relative = path.relative_to(storage_root().resolve())
        response: HttpResponseBase = HttpResponse()
        response["X-Accel-Redirect"] = f"{prefix}{relative.as_posix()}"
        response["Content-Type"] = "application/octet-stream"
        response["Content-Disposition"] = content_disposition_header(True, filename)
    else:
        response = FileResponse(
            MeteredFile(path, session_id, size_bytes),
            as_attachment=True,
            filename=filename,
        )
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@require_GET
def serve_local_file(request: HttpRequest, firmware_id: str) -> HttpResponseBase:
    """Serve a stored firmware file through a short-lived, bound, bounded signed link.

    The link is bound to the token, the firmware and the principal the token was
    issued to (the signed-in user or the signed browser cookie), expires after a few
    minutes and opens at most ``REDEMPTION_BUDGET`` times (resume and ranged
    requests); a replay by anyone else, after the budget or after the transfer
    ended is a 404. Only the first opening charges the file to the user.
    """
    token_str = request.GET.get("token", "")
    token = DownloadToken.objects.filter(
        token=token_str, status=DownloadToken.Status.USED
    ).first()
    if token is None or token.object_id != firmware_id:
        raise Http404
    if not verify_link(
        token_str,
        str(firmware_id),
        request.GET.get("exp", ""),
        request.GET.get("sig", ""),
        subject=subject_of(token),
    ):
        raise Http404
    if not owns_token(resolve_identity(request), token):
        logger.warning("Signed download link opened by another principal: %s", token.pk)
        raise Http404
    firmware = token.firmware
    if firmware is None or not (firmware.is_active and firmware.is_verified):
        raise Http404

    path = resolve_stored_path(firmware)
    if path is None:
        logger.error("Stored firmware file missing or outside storage: %s", firmware_id)
        raise Http404

    # Admission already applied the concurrent-transfer cap to this very download.
    decision = check_download_access(token.user, firmware, enforce_concurrency=False)
    if not decision.allowed:
        raise PermissionDenied(decision.reason)

    session = token.sessions.order_by("-started_at").first()
    if session is None:
        raise Http404
    size_bytes = path.stat().st_size
    try:
        with transaction.atomic():
            redemption = redeem_link(session, size_bytes)
            if redemption is None:
                raise Http404
            if redemption.first:
                finalize_served_download(token.user, firmware)
    except PermissionDenied as error:
        fail_session(session, str(error))
        raise
    FirmwareDownloadAttempt.objects.filter(
        session_id=session.pk, status="ready"
    ).update(status="downloading")

    return _serve_response(
        path, firmware.original_file_name or path.name, session.pk, size_bytes
    )


# ============================================================
# API Endpoints for AJAX
# ============================================================


@require_GET
def api_firmware_stats(
    request: HttpRequest, firmware_type: str, firmware_id: str
) -> JsonResponse:
    """Get firmware stats (views, downloads) for publicly listed firmware."""
    model_class = get_firmware_model(firmware_type)
    if not model_class:
        return JsonResponse({"error": "Invalid firmware type"}, status=404)

    firmware = get_public_firmware_queryset(model_class).filter(id=firmware_id).first()
    if firmware is None:
        return JsonResponse({"error": "Firmware not found"}, status=404)
    return JsonResponse(
        {"views": firmware.view_count, "downloads": firmware.download_count}
    )


AUTOCOMPLETE_KINDS: dict[str, tuple[str, ...]] = {
    "all": ("brand", "model", "variant", "chipset", "firmware", "blog"),
    "brands": ("brand",),
    "chipsets": ("chipset",),
    "models": ("model",),
    "variants": ("variant",),
    "firmwares": ("firmware",),
    "blog": ("blog",),
}


@require_GET
def api_search_autocomplete(request: HttpRequest) -> JsonResponse:
    """Catalogue autocomplete JSON, answered by the central search engine.

    Same ranking, synonyms, typo tolerance and visibility rules as the header
    combobox; ``type`` narrows to brands, chipsets, models, variants, firmwares or
    blog.
    """
    query = clean_query(request.GET.get("q"))
    kinds = AUTOCOMPLETE_KINDS.get(request.GET.get("type", "all"), ())
    try:
        limit = max(1, min(int(request.GET.get("limit", 10)), 20))
    except ValueError:
        limit = 10

    if len(query) < MIN_DEVICE_QUERY or not kinds:
        return JsonResponse({"results": [], "query": query})

    hits = engine_search(query, kinds=kinds, limit=limit, user=request.user)
    results = [
        {
            "type": hit.kind,
            "id": hit.value,
            "name": hit.title,
            "url": hit.url,
            "icon": hit.icon,
            "subtitle": hit.subtitle,
        }
        for hit in hits
    ]
    return JsonResponse({"results": results, "query": query, "count": len(results)})
