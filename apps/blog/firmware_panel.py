"""Live firmware summary shown beside automated model/brand/chipset posts."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.db.models import Q
from django.urls import reverse

from apps.blog.models import Post, PostSource


@dataclass
class CategorySummary:
    key: str
    label: str
    count: int
    browse_url: str


@dataclass
class FirmwareSummary:
    total: int = 0
    external: int = 0
    categories: list[CategorySummary] = field(default_factory=list)
    model_url: str = ""
    brand_url: str = ""
    brand_name: str = ""
    model_name: str = ""
    chipsets: list[tuple[str, str]] = field(default_factory=list)
    chipset_vendors: list[tuple[str, str]] = field(default_factory=list)
    models: list[tuple[str, str]] = field(default_factory=list)
    variants: list[tuple[str, str]] = field(default_factory=list)
    drivers: list[tuple[str, str]] = field(default_factory=list)
    tools: list[tuple[str, str]] = field(default_factory=list)
    guides: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class InventoryRow:
    name: str
    variant: str
    build: str
    android: str
    package: str
    size: str
    external: bool
    detail_url: str
    download_url: str


@dataclass
class InventoryGroup:
    key: str
    label: str
    rows: list[InventoryRow]


def firmware_inventory(post: Post) -> list[InventoryGroup]:
    """Approved firmware of the post's model grouped by category, with download links."""
    from apps.firmwares import catalog

    model = post.firmware_model
    if model is None:
        return []
    groups = []
    for key, label, items in catalog.group_by_category(
        catalog.get_all_firmwares_for_model(model)
    ):
        kwargs = [
            {"firmware_type": fw.firmware_type, "firmware_id": str(fw.pk)}
            for fw in items
        ]
        groups.append(
            InventoryGroup(
                key=key,
                label=label,
                rows=[
                    InventoryRow(
                        name=fw.original_file_name,
                        variant=fw.variant.name if fw.variant_id else "",
                        build=fw.build_number or "",
                        android=fw.android_version or "",
                        package=fw.get_package_format_display(),
                        size=catalog.format_file_size(fw.file_size),
                        external=bool(fw.is_external),
                        detail_url=reverse("firmwares:firmware_detail", kwargs=args),
                        download_url=reverse(
                            "firmwares:firmware_download", kwargs=args
                        ),
                    )
                    for fw, args in zip(items, kwargs, strict=True)
                ],
            )
        )
    return groups


def firmware_summary(post: Post) -> FirmwareSummary | None:
    """Render the published catalog graph relevant to a model, brand, chipset or guide."""
    from apps.firmwares import catalog
    from apps.firmwares.api import (
        chipsets_for_brand,
        chipsets_for_model,
        drivers_for_brand,
        drivers_for_chipset,
        drivers_for_model,
        guides_for_brand,
        guides_for_chipset,
        guides_for_model,
        tools_for_brand,
        tools_for_chipset,
        tools_for_model,
    )
    from apps.firmwares.models import (
        AutomatedBlogLink,
        GeneratedFlashingGuide,
        Model,
        Variant,
    )

    model = post.firmware_model
    brand = post.firmware_brand
    chipset = None
    current_guide = None
    if post.content_source == PostSource.AUTOMATED:
        automated_link = (
            AutomatedBlogLink.objects.filter(post_id=post.pk)
            .select_related("brand", "model", "chipset")
            .first()
        )
        if automated_link is not None:
            model = automated_link.model or model
            brand = automated_link.brand or brand
            chipset = automated_link.chipset
        current_guide = (
            GeneratedFlashingGuide.objects.filter(post_id=post.pk)
            .select_related("brand", "model")
            .first()
        )
        if current_guide is not None:
            model = current_guide.model
            brand = current_guide.brand

    if model is None and brand is None and chipset is None:
        return None

    if model is not None:
        firmwares = catalog.get_all_firmwares_for_model(model)
        chipsets = list(chipsets_for_model(model))
        related_models = [model]
        variants = list(
            Variant.objects.filter(model=model, is_active=True)
            .select_related("model__brand")
            .order_by("name")[:24]
        )
        drivers = drivers_for_model(model)
        tools = tools_for_model(model)
        guides = guides_for_model(model).exclude(post_id=post.pk)
        brand = model.brand
    elif chipset is not None:
        firmwares = catalog.get_public_firmwares(catalog.chipset_filter(chipset))
        chipsets = [chipset]
        related_models = list(
            Model.objects.filter(
                Q(chipset_ref=chipset) | Q(variants__chipset_ref=chipset),
                is_active=True,
            )
            .select_related("brand", "chipset_ref__vendor")
            .distinct()
            .order_by("brand__name", "name")[:8]
        )
        variants = list(
            Variant.objects.filter(
                model__in=related_models,
                chipset_ref=chipset,
                is_active=True,
            )
            .select_related("model__brand")
            .order_by("model__name", "name")[:24]
        )
        drivers = drivers_for_chipset(chipset)
        tools = tools_for_chipset(chipset)
        guides = guides_for_chipset(chipset).exclude(post_id=post.pk)
    else:
        if brand is None:
            return None
        firmwares = catalog.get_public_firmwares(brand=brand)
        chipsets = list(chipsets_for_brand(brand)[:12])
        related_models = list(
            Model.objects.filter(brand=brand, is_active=True)
            .select_related("brand", "chipset_ref__vendor")
            .order_by("name")[:8]
        )
        variants = list(
            Variant.objects.filter(model__in=related_models, is_active=True)
            .select_related("model__brand", "chipset_ref__vendor")
            .order_by("model__name", "name")[:24]
        )
        drivers = drivers_for_brand(brand)
        tools = tools_for_brand(brand)
        guides = guides_for_brand(brand).exclude(post_id=post.pk)

    summary = FirmwareSummary(
        total=len(firmwares),
        external=sum(1 for firmware in firmwares if firmware.is_external),
    )
    if brand is not None:
        summary.brand_name = brand.name
        summary.brand_url = reverse(
            "firmwares:brand_detail", kwargs={"slug": brand.slug}
        )
    if model is not None and brand is not None:
        summary.model_name = model.name
        summary.model_url = reverse(
            "firmwares:model_detail",
            kwargs={"brand_slug": brand.slug, "model_slug": model.slug},
        )
    if model is not None or chipset is not None or brand is not None:
        summary.models = [
            (
                f"{item.brand.name} {item.display_name}",
                reverse(
                    "firmwares:model_detail",
                    kwargs={"brand_slug": item.brand.slug, "model_slug": item.slug},
                ),
            )
            for item in related_models
        ]
        summary.variants = [
            (
                f"{variant.model.display_name} · {variant.name}"
                + (f" ({variant.model_code})" if variant.model_code else ""),
                reverse(
                    "firmwares:model_detail",
                    kwargs={
                        "brand_slug": variant.model.brand.slug,
                        "model_slug": variant.model.slug,
                    },
                )
                + f"#variant-{variant.slug}",
            )
            for variant in variants
        ]
    summary.chipsets = [
        (
            item.display_name,
            reverse("firmwares:chipset_detail", kwargs={"slug": item.slug}),
        )
        for item in chipsets
    ]
    summary.chipset_vendors = list(
        dict.fromkeys(
            (item.vendor.name, item.vendor.get_absolute_url()) for item in chipsets
        )
    )
    summary.drivers = [
        (driver.name, driver.get_absolute_url()) for driver in drivers[:8]
    ]
    summary.tools = [
        (
            tool.name,
            reverse("firmwares:flashing_tool_detail", kwargs={"slug": tool.slug}),
        )
        for tool in tools[:8]
    ]
    summary.guides = [
        (guide.post.title, guide.post.get_absolute_url()) for guide in guides[:8]
    ]

    for key, label, items in catalog.group_by_category(firmwares):
        params = {"type": key, "q": model.name if model is not None else ""}
        if brand is not None:
            params["brand"] = brand.slug
        elif chipset is not None:
            params["chipset"] = chipset.slug
        summary.categories.append(
            CategorySummary(
                key=key,
                label=label,
                count=len(items),
                browse_url=f"{reverse('firmwares:browse')}?{urlencode(params)}",
            )
        )
    return summary
