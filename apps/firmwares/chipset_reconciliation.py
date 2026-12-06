"""Conservatively link existing phone and tablet chipset references."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction

from apps.core.seeding import eager_background_tasks

from .chipsets import normalize_chipset, resolve_chipset, resolve_chipset_vendor
from .models import Chipset, ChipsetVendor, Model, Variant
from .signal_handlers import batched_blog_sync

OUT_OF_SCOPE_BRANDS = frozenset(
    {"honeywell", "keyence", "sonyaudio", "sony-audio", "ubiquiti"}
)
OUT_OF_SCOPE_MODELS = {
    ("asus", "transformer-aio-p1801"): "all-in-one computer",
    ("audi-ag", "sdis1"): "vehicle infotainment",
    ("google", "emulator"): "software emulator",
    ("google", "google-android-emulator"): "software emulator",
    ("google", "gcar-emulator"): "software emulator",
    ("honda", "a-da"): "vehicle infotainment",
    ("hp", "hp-engage-one-essential-all-in-one-system"): "all-in-one computer",
    ("hp", "slate21"): "all-in-one computer",
    ("hp", "slate-21-pro"): "all-in-one computer",
    ("nvidia", "shield"): "portable gaming device",
    ("porsche", "sdis1"): "vehicle infotainment",
    ("razer", "razer-edge"): "gaming handheld",
    ("razer", "razer-edge-5g"): "gaming handheld",
    ("sony", "nw-f880-series"): "audio player",
    ("sony", "nw-zx2"): "audio player",
    ("sony", "nwz-zx1"): "audio player",
}


@dataclass
class ChipsetReconciliationReport:
    """Counts and unresolved raw values from one reconciliation pass."""

    dry_run: bool
    models_linked: int = 0
    variants_linked: int = 0
    chipsets_created: int = 0
    vendors_created: int = 0
    out_of_scope_rows: int = 0
    unsupported_rows: int = 0
    recognized_chipsets: Counter[str] = field(default_factory=Counter)
    out_of_scope_values: Counter[str] = field(default_factory=Counter)
    unsupported_values: Counter[str] = field(default_factory=Counter)


class ChipsetReferenceConflict(RuntimeError):
    """An existing chipset slug conflicts with the normalized reference."""


def _out_of_scope_reason(brand_slug: str, model_slug: str) -> str | None:
    if brand_slug in OUT_OF_SCOPE_BRANDS:
        return "non-phone/tablet product category"
    if brand_slug == "zebra" and model_slug.startswith("tc"):
        return "Zebra handheld terminal, not a tablet"
    return OUT_OF_SCOPE_MODELS.get((brand_slug, model_slug))


def reconcile_chipset_references(
    *, dry_run: bool = False
) -> ChipsetReconciliationReport:
    """Link only recognized, in-scope raw chipset values on existing records."""
    report = ChipsetReconciliationReport(dry_run=dry_run)
    candidates: list[tuple[Model | Variant, str, str]] = []

    model_rows = (
        Model.objects.filter(chipset_ref__isnull=True)
        .exclude(chipset="")
        .select_related("brand")
        .order_by("pk")
    )
    for model in model_rows.iterator():
        brand_slug = model.brand.slug
        reason = _out_of_scope_reason(brand_slug, model.slug)
        if reason:
            report.out_of_scope_rows += 1
            report.out_of_scope_values[f"{brand_slug}/{model.slug}: {reason}"] += 1
            continue
        normalized = normalize_chipset(model.chipset)
        if normalized is None:
            report.unsupported_rows += 1
            report.unsupported_values[model.chipset.strip()] += 1
            continue
        candidates.append((model, model.chipset, normalized.slug))

    variant_rows = (
        Variant.objects.filter(chipset_ref__isnull=True)
        .exclude(chipset="")
        .select_related("model__brand")
        .order_by("pk")
    )
    for variant in variant_rows.iterator():
        brand_slug = variant.model.brand.slug
        reason = _out_of_scope_reason(brand_slug, variant.model.slug)
        if reason:
            report.out_of_scope_rows += 1
            report.out_of_scope_values[
                f"{brand_slug}/{variant.model.slug}: {reason}"
            ] += 1
            continue
        normalized = normalize_chipset(variant.chipset)
        if normalized is None:
            report.unsupported_rows += 1
            report.unsupported_values[variant.chipset.strip()] += 1
            continue
        candidates.append((variant, variant.chipset, normalized.slug))

    if not candidates:
        return report

    normalizations = {slug: normalize_chipset(raw) for _device, raw, slug in candidates}
    if any(normalized is None for normalized in normalizations.values()):
        raise ChipsetReferenceConflict("A candidate chipset stopped normalizing.")
    normalized_by_slug = {
        slug: normalized
        for slug, normalized in normalizations.items()
        if normalized is not None
    }
    for _device, _raw, slug in candidates:
        report.recognized_chipsets[normalized_by_slug[slug].display_name] += 1
    existing_chipsets = {
        row.slug: row
        for row in Chipset.objects.select_related("vendor").filter(
            slug__in=normalized_by_slug
        )
    }
    for slug, existing in existing_chipsets.items():
        normalized = normalized_by_slug[slug]
        if (
            existing.vendor.name != normalized.vendor
            or existing.name != normalized.name
        ):
            raise ChipsetReferenceConflict(
                f"Existing chipset {slug!r} is {existing.display_name!r}; "
                f"expected {normalized.display_name!r}."
            )
    report.chipsets_created = len(set(normalized_by_slug) - set(existing_chipsets))
    expected_vendors = {item.vendor for item in normalized_by_slug.values()}
    existing_vendors = set(
        ChipsetVendor.objects.filter(name__in=expected_vendors).values_list(
            "name", flat=True
        )
    )
    report.vendors_created = len(expected_vendors - existing_vendors)
    report.models_linked = sum(isinstance(device, Model) for device, _, _ in candidates)
    report.variants_linked = len(candidates) - report.models_linked

    if dry_run:
        return report

    with eager_background_tasks(), batched_blog_sync(), transaction.atomic():
        for vendor_name in sorted(expected_vendors):
            resolve_chipset_vendor(vendor_name)
        for device, raw, _slug in candidates:
            chipset = resolve_chipset(raw)
            if chipset is None:
                raise ChipsetReferenceConflict(
                    f"Chipset {raw!r} became unresolvable during reconciliation."
                )
            device.chipset_ref = chipset
            device.save(update_fields=["chipset_ref"])

    return report
