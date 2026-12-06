"""Queries for curated driver sources and their derived catalog relationships."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.db.models import Q, QuerySet

from .models import (
    Brand,
    Chipset,
    ChipsetVendor,
    DeviceDriver,
    FlashingTool,
    GeneratedFlashingGuide,
    Model,
    Variant,
)
from .tool_categories import published_guides


def _active_drivers() -> QuerySet[DeviceDriver]:
    return DeviceDriver.objects.filter(is_active=True).select_related(
        "brand", "chipset__vendor"
    )


def _chipset_ids_for_brand(brand: Brand):
    return Chipset.objects.filter(
        Q(models__brand=brand, models__is_active=True)
        | Q(
            variants__model__brand=brand,
            variants__model__is_active=True,
            variants__is_active=True,
        )
    ).values("pk")


def _brand_ids_for_chipset(chipset: Chipset):
    """Brands with an active model, or an active variant, built on the chipset."""
    return Brand.objects.filter(
        Q(models__chipset_ref=chipset, models__is_active=True)
        | Q(
            models__variants__chipset_ref=chipset,
            models__variants__is_active=True,
            models__is_active=True,
        )
    ).values("pk")


def _brand_ids_for_vendor(vendor: ChipsetVendor):
    """Brands with an active model, or an active variant, on one of the vendor's chips."""
    return Brand.objects.filter(
        Q(models__chipset_ref__vendor=vendor, models__is_active=True)
        | Q(
            models__variants__chipset_ref__vendor=vendor,
            models__variants__is_active=True,
            models__is_active=True,
        )
    ).values("pk")


def chipsets_for_model(model: Model) -> QuerySet[Chipset]:
    """Return canonical chipsets assigned to a model or one of its active variants."""
    return (
        Chipset.objects.filter(
            Q(pk=model.chipset_ref_id)
            | Q(variants__model=model, variants__is_active=True)
        )
        .select_related("vendor")
        .distinct()
        .order_by("vendor__name", "name")
    )


def chipsets_for_brand(brand: Brand) -> QuerySet[Chipset]:
    """Return canonical chipsets used by the brand's active models and variants."""
    return (
        Chipset.objects.filter(pk__in=_chipset_ids_for_brand(brand))
        .select_related("vendor")
        .order_by("vendor__name", "name")
    )


def chipsets_for_vendor(vendor: ChipsetVendor) -> QuerySet[Chipset]:
    """Return the canonical chipset records owned by a vendor."""
    return Chipset.objects.filter(vendor=vendor).select_related("vendor")


def models_for_chipset_vendor(vendor: ChipsetVendor) -> QuerySet[Model]:
    """Return active models whose model or active variant uses this vendor."""
    return (
        Model.objects.filter(
            Q(chipset_ref__vendor=vendor)
            | Q(variants__chipset_ref__vendor=vendor, variants__is_active=True),
            is_active=True,
        )
        .select_related("brand", "chipset_ref__vendor")
        .distinct()
        .order_by("brand__name", "name")
    )


def drivers_for_model(model: Model) -> QuerySet[DeviceDriver]:
    """Return exact chipset matches plus brand-level sources for a model."""
    chipset_ids = set(
        model.variants.filter(is_active=True, chipset_ref__isnull=False).values_list(
            "chipset_ref_id", flat=True
        )
    )
    if model.chipset_ref_id:
        chipset_ids.add(model.chipset_ref_id)

    match = Q(brand=model.brand, chipset__isnull=True)
    if chipset_ids:
        match |= Q(brand__isnull=True, chipset_id__in=chipset_ids)
        match |= Q(brand=model.brand, chipset_id__in=chipset_ids)
    return _active_drivers().filter(match).distinct().order_by("provider_name", "name")


def drivers_for_brand(brand: Brand) -> QuerySet[DeviceDriver]:
    """Return brand sources and chipset sources used by the brand's active models."""
    chipset_ids = _chipset_ids_for_brand(brand)
    match = Q(brand=brand, chipset__isnull=True) | Q(
        brand__isnull=True, chipset_id__in=chipset_ids
    )
    match |= Q(brand=brand, chipset_id__in=chipset_ids)
    return _active_drivers().filter(match).distinct().order_by("provider_name", "name")


def drivers_for_chipset(chipset: Chipset) -> QuerySet[DeviceDriver]:
    """Return chipset sources and brand sources for brands using the chipset."""
    brand_ids = _brand_ids_for_chipset(chipset)
    match = (
        Q(chipset=chipset, brand__isnull=True)
        | Q(chipset=chipset, brand_id__in=brand_ids)
        | Q(brand_id__in=brand_ids, chipset__isnull=True)
    )
    return _active_drivers().filter(match).distinct().order_by("provider_name", "name")


def drivers_for_chipset_vendor(vendor: ChipsetVendor) -> QuerySet[DeviceDriver]:
    """Return vendor-scoped sources and brand sources for devices using its chipsets."""
    brand_ids = _brand_ids_for_vendor(vendor)
    match = (
        Q(chipset__vendor=vendor)
        | Q(brand_id__in=brand_ids, chipset__isnull=True)
        | Q(brand_id__in=brand_ids, chipset__vendor=vendor)
    )
    return _active_drivers().filter(match).distinct().order_by("provider_name", "name")


def tool_scope(
    brand_ids: Iterable[Any],
    chipset_ids: Iterable[Any],
    *,
    include_unscoped: bool = False,
) -> Q:
    """Match tools whose declared brand and chipset limits both admit a device.

    A tool limited to brands must list one of ``brand_ids``, a tool limited to
    chipsets must list one of ``chipset_ids``, and a tool with both limits must meet
    both: an OEM tool for one brand's MediaTek phones is never offered for that
    brand's Qualcomm phones or for another brand. Generic tools without either limit
    match only with ``include_unscoped``. Apply the result in one ``filter()`` call so
    the relation joins are shared between the alternatives.
    """
    match = (
        Q(supported_brands__in=brand_ids, chipsets__isnull=True)
        | Q(supported_brands__isnull=True, chipsets__in=chipset_ids)
        | Q(supported_brands__in=brand_ids, chipsets__in=chipset_ids)
    )
    if include_unscoped:
        match |= Q(supported_brands__isnull=True, chipsets__isnull=True)
    return match


def brand_tool_scope(brand: Brand) -> Q:
    """:func:`tool_scope` for the brand and the chipsets of its catalogued devices."""
    return tool_scope([brand.pk], _chipset_ids_for_brand(brand))


def _listed_tools(match: Q) -> QuerySet[FlashingTool]:
    return (
        FlashingTool.objects.filter(match, is_active=True)
        .exclude(category__slug="oem-usb-drivers")
        .select_related("category")
        .prefetch_related("supported_brands", "chipsets__vendor")
        .distinct()
        .order_by("-is_featured", "name")
    )


def tools_for_chipset(chipset: Chipset) -> QuerySet[FlashingTool]:
    """Return active tools scoped to the chipset.

    A tool that is also limited to brands is listed only when one of those brands
    builds a catalogued device on the chipset.
    """
    return _listed_tools(
        Q(supported_brands__isnull=True, chipsets=chipset)
        | Q(supported_brands__in=_brand_ids_for_chipset(chipset), chipsets=chipset)
    )


def tools_for_brand(brand: Brand) -> QuerySet[FlashingTool]:
    """Return active tools whose limits admit the brand and its catalogued chipsets."""
    return _listed_tools(brand_tool_scope(brand))


def tools_for_model(model: Model) -> QuerySet[FlashingTool]:
    """Return active tools whose limits admit the model's brand and chipsets.

    The chipsets are the model's own and those of its active variants, so a model
    sold on two chipset vendors lists the tools of both.
    """
    return _listed_tools(tool_scope([model.brand_id], chipsets_for_model(model)))


def tools_for_chipset_vendor(vendor: ChipsetVendor) -> QuerySet[FlashingTool]:
    """Return active tools whose limits admit devices built on the vendor's chipsets."""
    return _listed_tools(
        tool_scope(
            _brand_ids_for_vendor(vendor),
            Chipset.objects.filter(vendor=vendor).values("pk"),
        )
    )


def compatible_tools(
    brand: Brand, model: Model | None = None
) -> QuerySet[FlashingTool]:
    """Return active tools usable on the model, or on any catalogued brand device.

    Unlike the listing queries this includes generic tools without brand or chipset
    limits (such as ADB and Fastboot), which a generated guide may recommend.
    """
    chipset_ids = (
        chipsets_for_model(model)
        if model is not None
        else _chipset_ids_for_brand(brand)
    )
    return _listed_tools(tool_scope([brand.pk], chipset_ids, include_unscoped=True))


def models_for_tool(tool: FlashingTool) -> QuerySet[Model]:
    """Return active models admitted by every brand and chipset limit of the tool."""
    brand_ids = list(tool.supported_brands.values_list("pk", flat=True))
    chipset_ids = list(tool.chipsets.values_list("pk", flat=True))
    if not brand_ids and not chipset_ids:
        return Model.objects.none()
    models = Model.objects.filter(is_active=True)
    if brand_ids:
        models = models.filter(brand_id__in=brand_ids)
    if chipset_ids:
        models = models.filter(
            Q(chipset_ref_id__in=chipset_ids)
            | Q(variants__chipset_ref_id__in=chipset_ids, variants__is_active=True)
        )
    return (
        models.select_related("brand", "chipset_ref__vendor")
        .distinct()
        .order_by("brand__name", "name")
    )


def guides_for_brand(brand: Brand) -> QuerySet[GeneratedFlashingGuide]:
    """Return published guides directly catalogued for this brand."""
    return (
        published_guides()
        .filter(brand=brand)
        .select_related("post", "brand", "model", "template")
    )


def guides_for_model(model: Model) -> QuerySet[GeneratedFlashingGuide]:
    """Return published model guides and the brand guides applicable to the model."""
    return (
        published_guides()
        .filter(Q(model=model) | Q(model__isnull=True, brand=model.brand))
        .select_related("post", "brand", "model", "template")
    )


def guides_for_chipset(chipset: Chipset) -> QuerySet[GeneratedFlashingGuide]:
    """Return published model guides and relevant brand guides for a chipset."""
    brand_ids = _brand_ids_for_chipset(chipset)
    return (
        published_guides()
        .filter(
            Q(model__chipset_ref=chipset)
            | Q(model__variants__chipset_ref=chipset, model__variants__is_active=True)
            | Q(model__isnull=True, brand_id__in=brand_ids)
        )
        .select_related("post", "brand", "model", "template")
        .distinct()
    )


def guides_for_chipset_vendor(
    vendor: ChipsetVendor,
) -> QuerySet[GeneratedFlashingGuide]:
    """Return published model guides and relevant brand guides for a chipset vendor."""
    brand_ids = _brand_ids_for_vendor(vendor)
    return (
        published_guides()
        .filter(
            Q(model__chipset_ref__vendor=vendor)
            | Q(
                model__variants__chipset_ref__vendor=vendor,
                model__variants__is_active=True,
            )
            | Q(model__isnull=True, brand_id__in=brand_ids)
        )
        .select_related("post", "brand", "model", "template")
        .distinct()
    )


def drivers_for_tool(tool: FlashingTool) -> QuerySet[DeviceDriver]:
    """Return reviewed sources whose brand/chipset scope matches this tool."""
    brand_ids = tool.supported_brands.values("pk")
    chipset_ids = tool.chipsets.values("pk")
    match = Q(brand_id__in=brand_ids, chipset__isnull=True)
    match |= Q(brand__isnull=True, chipset_id__in=chipset_ids)
    match |= Q(brand_id__in=brand_ids, chipset_id__in=chipset_ids)
    return _active_drivers().filter(match).distinct().order_by("provider_name", "name")


def tools_for_driver(driver: DeviceDriver) -> QuerySet[FlashingTool]:
    """Return active tools matching every explicit scope selected on a driver."""
    tools = FlashingTool.objects.filter(is_active=True).exclude(
        category__slug="oem-usb-drivers"
    )
    if driver.brand_id:
        tools = tools.filter(supported_brands=driver.brand)
    if driver.chipset_id:
        tools = tools.filter(chipsets=driver.chipset)
    return tools.select_related("category").distinct().order_by("-is_featured", "name")


def models_for_driver(driver: DeviceDriver) -> QuerySet[Model]:
    """Derive model links from the driver's selected brand and chipset."""
    models = Model.objects.filter(is_active=True)
    if driver.brand_id:
        models = models.filter(brand_id=driver.brand_id)
    if driver.chipset_id:
        models = models.filter(
            Q(chipset_ref_id=driver.chipset_id)
            | Q(
                variants__chipset_ref_id=driver.chipset_id,
                variants__is_active=True,
            )
        )
    return (
        models.select_related("brand", "chipset_ref__vendor")
        .prefetch_related("variants__chipset_ref__vendor")
        .distinct()
        .order_by("brand__name", "name")
    )


def guides_for_driver(
    driver: DeviceDriver,
) -> QuerySet[GeneratedFlashingGuide]:
    """Find published guides for the selected brand and/or chipset scope."""
    guides = published_guides()
    if driver.brand_id:
        guides = guides.filter(brand_id=driver.brand_id)
    if driver.chipset is not None:
        brand_ids = _brand_ids_for_chipset(driver.chipset)
        guides = guides.filter(
            Q(model__isnull=True, brand_id__in=brand_ids)
            | Q(model__chipset_ref_id=driver.chipset_id)
            | Q(
                model__variants__chipset_ref_id=driver.chipset_id,
                model__variants__is_active=True,
            )
        )
    return guides.distinct()


def drivers_for_guide(guide: GeneratedFlashingGuide) -> QuerySet[DeviceDriver]:
    """Resolve current driver sources for a generated brand or model guide."""
    if guide.model_id:
        model = guide.model
        if model is not None:
            return drivers_for_model(model)
    return drivers_for_brand(guide.brand)


def tools_for_guide(guide: GeneratedFlashingGuide) -> QuerySet[FlashingTool]:
    """Resolve current tool sources for a generated brand or model guide."""
    if guide.model_id:
        model = guide.model
        if model is not None:
            return tools_for_model(model)
    return tools_for_brand(guide.brand)


def attach_guide_resources(
    guides: QuerySet[GeneratedFlashingGuide] | list[GeneratedFlashingGuide],
    limit: int,
) -> list[GeneratedFlashingGuide]:
    """Attach current catalog links for rendering a bounded set of public guides."""
    items = list(guides[:limit])
    for guide in items:
        if guide.model_id and guide.model is not None:
            guide.related_models = [guide.model]
            guide.related_variants = list(
                guide.model.variants.filter(is_active=True)
                .select_related("chipset_ref__vendor")
                .order_by("name")[:12]
            )
            guide.related_chipsets = list(chipsets_for_model(guide.model)[:8])
        else:
            guide.related_models = list(
                Model.objects.filter(brand=guide.brand, is_active=True)
                .select_related("brand", "chipset_ref__vendor")
                .order_by("name")[:8]
            )
            guide.related_variants = list(
                Variant.objects.filter(model__in=guide.related_models, is_active=True)
                .select_related("model", "chipset_ref__vendor")
                .order_by("model__name", "name")[:12]
            )
            guide.related_chipsets = list(chipsets_for_brand(guide.brand)[:8])
        guide.related_chipset_vendors = list(
            {chipset.vendor for chipset in guide.related_chipsets}
        )
        guide.driver_sources = list(drivers_for_guide(guide)[:4])
        guide.related_tools = list(tools_for_guide(guide)[:4])
    return items
