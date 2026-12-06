"""apps.firmwares.views_flashing — Public flashing tools and guides hub."""

from __future__ import annotations

import logging
from typing import Protocol, cast

from django.core.paginator import Paginator
from django.db.models import F, Prefetch, Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_safe
from django.views.decorators.vary import vary_on_headers

from apps.core.search import list_search_context, search_queryset
from apps.core.view_counter import should_count

from .driver_catalog import (
    attach_guide_resources,
    brand_tool_scope,
    drivers_for_tool,
    guides_for_driver,
    models_for_driver,
    models_for_tool,
    tools_for_driver,
)
from .models import (
    Brand,
    Chipset,
    ChipsetVendor,
    DeviceDriver,
    FlashingGuideTemplate,
    FlashingTool,
    FlashingToolCategory,
)
from .search_providers import DRIVER_FIELDS, GUIDE_FIELDS, TOOL_FIELDS
from .tool_categories import (
    CategoryIndex,
    listed_groups,
    published_guides,
    resolve_category,
)

logger = logging.getLogger(__name__)

GUIDES_PAGE_SIZE = 12


class _CategoryWithCounts(Protocol):
    """A category annotated with counts for the browse-by template."""

    tool_total: int
    guide_total: int


def _published_guides():
    """Guides whose blog post is live; drafts are never exposed publicly."""
    return published_guides()


@vary_on_headers("HX-Request")
@require_safe
def flashing_tools(request: HttpRequest) -> HttpResponse:
    """Tools and guides hub: tools by category, featured tools and latest guides.

    Search and filters can use the tool's explicit brand/chipset links. Brand
    applicability derived from a device catalogue entry requires an exact chipset
    match and is limited to tools with no explicit brand restriction.
    """
    platform = request.GET.get("platform", "").strip()
    valid_platform = platform if platform in dict(FlashingTool.Platform.choices) else ""
    category_slug = request.GET.get("category", "").strip()
    category_options = (
        FlashingToolCategory.objects.filter(
            is_active=True,
            kind=FlashingToolCategory.Kind.GENERAL,
            tools__is_active=True,
            tools__category__is_active=True,
        )
        .exclude(slug="oem-usb-drivers")
        .distinct()
    )
    if category_slug and category_options.filter(slug=category_slug).exists():
        valid_category = category_slug
    else:
        valid_category = ""
    tool_type = request.GET.get("tool_type", "").strip()
    valid_tool_type = (
        tool_type if tool_type in dict(FlashingTool.ToolType.choices) else ""
    )
    brand_value = request.GET.get("brand", "").strip()
    selected_brand = (
        Brand.objects.filter(pk=brand_value).first()
        if brand_value.isdigit()
        else Brand.objects.filter(slug=brand_value).first()
    )
    vendor_slug = request.GET.get("vendor", "").strip()
    selected_vendor = ChipsetVendor.objects.filter(
        slug=vendor_slug, is_active=True
    ).first()
    tool_filter = Q(is_active=True, category__is_active=True)
    if valid_platform:
        tool_filter &= Q(platform=valid_platform)
    if valid_category:
        tool_filter &= Q(category__slug=valid_category)
    if valid_tool_type:
        tool_filter &= Q(tool_type=valid_tool_type)
    if vendor_slug and selected_vendor is not None:
        tool_filter &= Q(chipsets__vendor=selected_vendor)
    else:
        vendor_slug = ""
    if selected_brand is not None:
        tool_filter &= brand_tool_scope(selected_brand)
    base = FlashingTool.objects.filter(tool_filter).exclude(
        category__slug="oem-usb-drivers"
    )
    result = search_queryset(base, request.GET.get("q"), TOOL_FIELDS)
    tools = (
        result.queryset.distinct()
        .select_related("category")
        .prefetch_related("supported_brands", "chipsets__vendor")
        .order_by("-is_featured", "name")
    )
    tool_total = tools.count()
    categories = list(
        FlashingToolCategory.objects.filter(
            is_active=True, kind=FlashingToolCategory.Kind.GENERAL
        )
        .prefetch_related(Prefetch("tools", queryset=tools, to_attr="active_tools"))
        .order_by("sort_order", "name")
    )
    has_filters = bool(
        result.is_active
        or valid_platform
        or valid_category
        or valid_tool_type
        or selected_brand
        or selected_vendor
    )
    browse_groups = []
    if not has_filters:
        index = CategoryIndex.build()
        browse_groups = list(
            listed_groups(
                index,
                kinds=(
                    FlashingToolCategory.Kind.CHIPSET_VENDOR,
                    FlashingToolCategory.Kind.OS_TYPE,
                ),
            )
        )
        for _label, rows in browse_groups:
            for category, children in rows:
                counted_category = cast(_CategoryWithCounts, category)
                counted_category.tool_total, counted_category.guide_total = (
                    index.counts(category)
                )
                for child in children:
                    counted_child = cast(_CategoryWithCounts, child)
                    counted_child.tool_total, counted_child.guide_total = index.counts(
                        child
                    )
    vendor_options = (
        ChipsetVendor.objects.filter(
            is_active=True,
            chipsets__flashing_tools__is_active=True,
            chipsets__flashing_tools__category__is_active=True,
        )
        .exclude(chipsets__flashing_tools__category__slug="oem-usb-drivers")
        .distinct()
        .order_by("name")
    )
    driver_total = DeviceDriver.objects.filter(is_active=True).count()
    context = {
        "categories": categories,
        "browse_groups": browse_groups,
        "featured_tools": [] if has_filters else tools.filter(is_featured=True)[:6],
        "tool_total": tool_total,
        "total_tools": FlashingTool.objects.filter(is_active=True)
        .exclude(category__slug="oem-usb-drivers")
        .count(),
        "driver_total": driver_total,
        "guide_total": _published_guides().count(),
        "latest_guides": (
            [] if has_filters else attach_guide_resources(_published_guides(), 6)
        ),
        "guide_types": FlashingGuideTemplate.GuideType.choices,
        "platform_choices": FlashingTool.Platform.choices,
        "current_platform": valid_platform,
        "category_options": category_options.order_by("name"),
        "current_category": valid_category,
        "tool_type_choices": FlashingTool.ToolType.choices,
        "current_tool_type": valid_tool_type,
        "vendor_options": vendor_options,
        "current_vendor": vendor_slug,
        "selected_brand": selected_brand,
        "selected_brand_value": str(selected_brand.pk) if selected_brand else "",
        "selected_brand_name": selected_brand.name if selected_brand else "",
        "has_tool_filters": has_filters,
        "tools_url": reverse("firmwares:flashing_tools"),
        **list_search_context(
            result, tool_total, user=request.user, kinds=("tool", "chipset", "brand")
        ),
    }
    if request.headers.get("HX-Request"):
        return render(request, "firmwares/fragments/tool_results.html", context)
    return render(request, "firmwares/flashing_tools.html", context)


@require_GET
def driver_directory(request: HttpRequest) -> HttpResponse:
    """Browse reviewed driver source metadata by manufacturer or chipset."""
    drivers = DeviceDriver.objects.filter(is_active=True).select_related(
        "brand", "chipset__vendor"
    )
    brand_slug = request.GET.get("brand", "").strip()
    selected_brand = (
        Brand.objects.filter(slug=brand_slug).first() if brand_slug else None
    )
    if brand_slug and selected_brand is None:
        brand_slug = ""
    if selected_brand is not None:
        from .driver_catalog import drivers_for_brand

        drivers = drivers_for_brand(selected_brand)

    chipset_slug = request.GET.get("chipset", "").strip()
    selected_chipset = (
        Chipset.objects.select_related("vendor").filter(slug=chipset_slug).first()
        if chipset_slug
        else None
    )
    if chipset_slug and selected_chipset is None:
        chipset_slug = ""
    if selected_chipset is not None:
        if selected_brand is not None:
            drivers = drivers.filter(
                Q(chipset=selected_chipset) | Q(chipset__isnull=True)
            )
        else:
            from .driver_catalog import drivers_for_chipset

            drivers = drivers_for_chipset(selected_chipset)

    source_type = request.GET.get("source_type", "").strip()
    if source_type not in dict(DeviceDriver.SourceType.choices):
        source_type = ""
    if source_type:
        drivers = drivers.filter(source_type=source_type)

    platform = request.GET.get("platform", "").strip()
    if platform not in dict(DeviceDriver.Platform.choices):
        platform = ""
    if platform:
        drivers = drivers.filter(platform=platform)

    result = search_queryset(drivers, request.GET.get("q"), DRIVER_FIELDS)
    paginator = Paginator(result.queryset.order_by("provider_name", "name"), 24)
    page = paginator.get_page(request.GET.get("page"))
    page_query = request.GET.copy()
    page_query.pop("page", None)
    pagination_query = f"{page_query.urlencode()}&" if page_query else ""
    context = {
        "drivers": page,
        "driver_total": paginator.count,
        "brands": Brand.objects.filter(
            Q(driver_sources__is_active=True)
            | Q(
                models__chipset_ref__driver_sources__is_active=True,
                models__is_active=True,
            )
            | Q(
                models__variants__chipset_ref__driver_sources__is_active=True,
                models__variants__is_active=True,
                models__is_active=True,
            )
        )
        .distinct()
        .order_by("name"),
        "chipsets": Chipset.objects.filter(driver_sources__is_active=True)
        .select_related("vendor")
        .distinct()
        .order_by("vendor__name", "name"),
        "source_types": DeviceDriver.SourceType.choices,
        "platform_choices": DeviceDriver.Platform.choices,
        "selected_brand": selected_brand,
        "selected_brand_slug": brand_slug,
        "selected_chipset": selected_chipset,
        "selected_chipset_slug": chipset_slug,
        "selected_source_type": source_type,
        "selected_platform": platform,
        "pagination_query": pagination_query,
        **list_search_context(
            result,
            paginator.count,
            user=request.user,
            kinds=("brand", "chipset", "driver"),
        ),
    }
    return render(request, "firmwares/driver_directory.html", context)


@require_GET
def driver_detail(request: HttpRequest, slug: str) -> HttpResponse:
    """Show a reviewed source and derive its related models and published guides."""
    driver = get_object_or_404(
        DeviceDriver.objects.filter(is_active=True).select_related(
            "brand", "chipset__vendor"
        ),
        slug=slug,
    )
    models_page = Paginator(models_for_driver(driver), 24).get_page(
        request.GET.get("page")
    )
    page_query = request.GET.copy()
    page_query.pop("page", None)
    pagination_query = f"{page_query.urlencode()}&" if page_query else ""
    guides = attach_guide_resources(guides_for_driver(driver), 6)
    context = {
        "driver": driver,
        "models": models_page,
        "model_total": models_page.paginator.count,
        "guides": guides,
        "tools": tools_for_driver(driver)[:8],
        "pagination_query": pagination_query,
    }
    return render(request, "firmwares/driver_detail.html", context)


@vary_on_headers("HX-Request")
@require_safe
def flashing_guides(request: HttpRequest) -> HttpResponse:
    """Paginated list of published flashing guides, filterable by type and brand.

    ``q`` searches guide titles, brands and devices through the shared engine.
    """
    guide_type = request.GET.get("type", "").strip()
    brand_slug = request.GET.get("brand", "").strip()
    category_slug = request.GET.get("category", "").strip()
    guides = _published_guides()
    index = CategoryIndex.build()
    listed = index.listed()
    category = next((cat for cat in listed if cat.slug == category_slug), None)
    if category is not None:
        guides = guides.filter(pk__in=index.guide_ids(category))
    else:
        category_slug = ""
    if guide_type in dict(FlashingGuideTemplate.GuideType.choices):
        guides = guides.filter(template__guide_type=guide_type)
    else:
        guide_type = ""
    if brand_slug:
        guides = guides.filter(brand__slug=brand_slug)
    result = search_queryset(guides, request.GET.get("q"), GUIDE_FIELDS)

    page = Paginator(result.queryset, GUIDES_PAGE_SIZE).get_page(
        request.GET.get("page")
    )
    attach_guide_resources(list(page.object_list), len(page.object_list))
    context = {
        "guides": page,
        "guide_types": FlashingGuideTemplate.GuideType.choices,
        "brands": Brand.objects.filter(generated_guides__isnull=False)
        .distinct()
        .order_by("name"),
        "selected_type": guide_type,
        "selected_brand": brand_slug,
        "selected_category": category_slug,
        "category_options": [
            cat
            for cat in listed
            if index.guide_ids(cat) and cat.kind != FlashingToolCategory.Kind.GENERAL
        ],
        **list_search_context(
            result,
            page.paginator.count,
            user=request.user,
            kinds=("brand", "model", "tool"),
        ),
    }
    if request.headers.get("HX-Request"):
        return render(request, "firmwares/fragments/guide_results.html", context)
    return render(request, "firmwares/flashing_guides.html", context)


def flashing_category(request: HttpRequest, slug: str) -> HttpResponse:
    """Tools and guides of one category (vendor, family, brand or operating system).

    Only categories that hold an active tool or a published guide (or have a child
    that does) are public. A renamed category redirects to its current slug; an empty
    one redirects to its listed parent, else answers 404.
    """
    if slug == "oem-usb-drivers":
        return redirect("firmwares:driver_directory", permanent=True)
    category, renamed = resolve_category(slug)
    if category is None:
        raise Http404("No such category.")
    if renamed:
        return redirect(category, permanent=True)
    index = CategoryIndex.build()
    parent = category.parent
    listed_parent = parent if parent is not None and index.is_listed(parent) else None
    if not index.is_listed(category):
        if listed_parent is not None:
            return redirect(listed_parent)
        raise Http404("This category is empty.")
    tools = (
        FlashingTool.objects.filter(pk__in=index.tool_ids(category), is_active=True)
        .select_related("category")
        .prefetch_related("supported_brands", "chipsets__vendor")
        .order_by("-is_featured", "name")
    )
    guides = attach_guide_resources(
        _published_guides().filter(pk__in=index.guide_ids(category)), 12
    )
    return render(
        request,
        "firmwares/flashing_category.html",
        {
            "category": category,
            "parent": listed_parent,
            "children": [
                (child, *index.counts(child))
                for child in index.listed_children(category)
            ],
            "tools": tools,
            "guides": guides,
            "tool_total": len(index.tool_ids(category)),
            "guide_total": len(index.guide_ids(category)),
            "guides_url": f"{reverse('firmwares:flashing_guides')}?category={category.slug}",
        },
    )


def flashing_tool_detail(request: HttpRequest, slug: str) -> HttpResponse:
    """Single flashing tool detail page."""
    if FlashingTool.objects.filter(
        slug=slug, category__slug="oem-usb-drivers"
    ).exists():
        return redirect("firmwares:driver_directory", permanent=True)
    tool = get_object_or_404(
        FlashingTool.objects.select_related("category"),
        slug=slug,
        is_active=True,
    )
    if should_count(request, "tool", tool.pk):
        FlashingTool.objects.filter(pk=tool.pk).update(views_count=F("views_count") + 1)
        tool.views_count += 1

    related_guides = attach_guide_resources(
        _published_guides().filter(template__recommended_tools=tool).distinct(),
        5,
    )

    return render(
        request,
        "firmwares/flashing_tool_detail.html",
        {
            "tool": tool,
            "brands": tool.supported_brands.all().order_by("name"),
            "chipsets": tool.chipsets.select_related("vendor").order_by(
                "vendor__name", "name"
            ),
            "related_drivers": drivers_for_tool(tool)[:8],
            "related_models": models_for_tool(tool)[:12],
            "related_guides": related_guides,
            "breadcrumbs": [
                {"label": "Flashing Tools", "url": "/firmwares/tools/"},
                {"label": tool.category.name},
                {"label": tool.name},
            ],
        },
    )
