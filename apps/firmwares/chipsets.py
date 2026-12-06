"""Chipset normalisation and resolution.

Raw chipset text (``"Mediatek Helio G100 Ultra (6nm)"``) is reduced to a vendor,
family and name, then resolved to a single :class:`~apps.firmwares.models.Chipset`
row so models, variants, tools and pages share one entity.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction
from django.utils.text import slugify

if TYPE_CHECKING:
    from .models import Chipset

MAX_RAW_LENGTH = 256

MEDIATEK = "MediaTek"
QUALCOMM = "Qualcomm"
SAMSUNG = "Samsung"
UNISOC = "Unisoc"
HISILICON = "HiSilicon"
GOOGLE = "Google"
ROCKCHIP = "Rockchip"
ALLWINNER = "Allwinner"
APPLE = "Apple"
ASR = "ASR Microelectronics"
BROADCOM = "Broadcom"
INTEL = "Intel"
LG = "LG"
MARVELL = "Marvell"
NVIDIA = "NVIDIA"
PINECONE = "Pinecone"
SMARTER_SILICON = "SmarterSilicon"
ST_ERICSSON = "ST-Ericsson"
TEXAS_INSTRUMENTS = "Texas Instruments"
WONDERMEDIA = "WonderMedia"
XRING = "XRing"

# Smartphone and tablet SoC vendors only (canonical labels). Intel is limited to
# mobile Atom, Quark, Celeron and Merrifield parts; non-mobile parts remain unlinked.
# Samsung means Exynos, HiSilicon means Kirin, Google means Tensor, Apple means
# A-series (iPhone, iPad) and M-series (iPad), and Unisoc also covers Spreadtrum and
# the RDA Microelectronics parts Unisoc acquired.
SUPPORTED_CHIPSET_VENDORS: tuple[str, ...] = (
    MEDIATEK,
    QUALCOMM,
    SAMSUNG,
    UNISOC,
    HISILICON,
    GOOGLE,
    ROCKCHIP,
    ALLWINNER,
    APPLE,
    ASR,
    BROADCOM,
    INTEL,
    LG,
    MARVELL,
    NVIDIA,
    PINECONE,
    SMARTER_SILICON,
    ST_ERICSSON,
    TEXAS_INSTRUMENTS,
    WONDERMEDIA,
    XRING,
)

# Lower-cased spellings that map to a canonical vendor label.
_VENDOR_ALIASES: dict[str, str] = {
    "mediatek": MEDIATEK,
    "mtk": MEDIATEK,
    "qualcomm": QUALCOMM,
    "snapdragon": QUALCOMM,
    "samsung": SAMSUNG,
    "samsung exynos": SAMSUNG,
    "exynos": SAMSUNG,
    "unisoc": UNISOC,
    "spreadtrum": UNISOC,
    "sprd": UNISOC,
    "rda": UNISOC,
    "rda microelectronics": UNISOC,
    "hisilicon": HISILICON,
    "huawei hisilicon": HISILICON,
    "kirin": HISILICON,
    "google": GOOGLE,
    "google tensor": GOOGLE,
    "tensor": GOOGLE,
    "rockchip": ROCKCHIP,
    "allwinner": ALLWINNER,
    "apple": APPLE,
    "apple silicon": APPLE,
    "asr": ASR,
    "asr microelectronics": ASR,
    "broadcom": BROADCOM,
    "intel": INTEL,
    "lg": LG,
    "marvell": MARVELL,
    "nvidia": NVIDIA,
    "nvidia corporation": NVIDIA,
    "pinecone": PINECONE,
    "smartersilicon": SMARTER_SILICON,
    "smarter silicon": SMARTER_SILICON,
    "st-ericsson": ST_ERICSSON,
    "stericsson": ST_ERICSSON,
    "texas instruments": TEXAS_INSTRUMENTS,
    "ti": TEXAS_INSTRUMENTS,
    "wondermedia": WONDERMEDIA,
    "xring": XRING,
}

# (vendor label, pattern identifying the vendor in raw text)
_VENDOR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (MEDIATEK, re.compile(r"mediatek|\bmt\s?\d{4}|helio|dimensity", re.IGNORECASE)),
    (
        QUALCOMM,
        re.compile(
            r"qualcomm|snapdragon|\bqti\b|\bsm\d{4}|\bsdm\d+|\bmsm\d+"
            r"|\bqcm\d{4}|\bqcs\d{4}",
            re.IGNORECASE,
        ),
    ),
    (SAMSUNG, re.compile(r"samsung|exynos", re.IGNORECASE)),
    (
        UNISOC,
        re.compile(
            r"unisoc|spreadtrum|\bsprd\b|\bsc\d{4}|\bums\d{3,4}"
            r"|rda microelectronics|\brda\s?\d{4}",
            re.IGNORECASE,
        ),
    ),
    (APPLE, re.compile(r"\bapple\b|\bbionic\b", re.IGNORECASE)),
    (HISILICON, re.compile(r"hisilicon|kirin", re.IGNORECASE)),
    (GOOGLE, re.compile(r"\bgoogle\b|\btensor\b", re.IGNORECASE)),
    (ROCKCHIP, re.compile(r"rockchip|\brk\d{4}", re.IGNORECASE)),
    (ALLWINNER, re.compile(r"allwinner|sunxi|\bsun\d+i\b", re.IGNORECASE)),
    (ASR, re.compile(r"asr microelectronics|\basr\s?\d{4}\b", re.IGNORECASE)),
    (BROADCOM, re.compile(r"broadcom|\bbcm\d+|\bmp\d{4}\b|\beos\d", re.IGNORECASE)),
    (
        INTEL,
        re.compile(
            r"\b(?:atom\s+)?z\d{4}[a-z]?\b|\bc\d{4}(?:rk)?\b"
            r"|\bx[57]-[a-z0-9]+\b|\bn(?:2807|2930)\b|\bmerrifield\b",
            re.IGNORECASE,
        ),
    ),
    (LG, re.compile(r"\blg\b", re.IGNORECASE)),
    (MARVELL, re.compile(r"marvell", re.IGNORECASE)),
    (NVIDIA, re.compile(r"nvidia", re.IGNORECASE)),
    (PINECONE, re.compile(r"pinecone", re.IGNORECASE)),
    (SMARTER_SILICON, re.compile(r"smartersilicon|smarter silicon", re.IGNORECASE)),
    (ST_ERICSSON, re.compile(r"st[- ]?ericsson", re.IGNORECASE)),
    (
        TEXAS_INSTRUMENTS,
        re.compile(r"texas instruments|\bti\b|\bomap\d+\b", re.IGNORECASE),
    ),
    (WONDERMEDIA, re.compile(r"wondermedia", re.IGNORECASE)),
    (XRING, re.compile(r"\bxring\b", re.IGNORECASE)),
)
_VENDOR_PREFIX = re.compile(
    r"^(mediatek|qualcomm|samsung|unisoc|spreadtrum|sprd|apple|hisilicon|google"
    r"|rockchip|allwinner|rda microelectronics|qti|asr microelectronics|asr"
    r"|broadcom|intel|lg|marvell|nvidia|pinecone|smartersilicon|smarter silicon"
    r"|st[- ]?ericsson|texas instruments|ti|wondermedia|xring)\s+",
    re.IGNORECASE,
)
# (vendor, family label, pattern on the name). Families are scoped to their vendor
# so an Allwinner T507 is never mistaken for a Unisoc T-series part.
_FAMILY_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (MEDIATEK, "Helio", re.compile(r"\bhelio\b", re.IGNORECASE)),
    (MEDIATEK, "Dimensity", re.compile(r"\bdimensity\b", re.IGNORECASE)),
    (QUALCOMM, "Snapdragon", re.compile(r"\bsnapdragon\b", re.IGNORECASE)),
    (SAMSUNG, "Exynos", re.compile(r"\bexynos\b", re.IGNORECASE)),
    (HISILICON, "Kirin", re.compile(r"\bkirin\b", re.IGNORECASE)),
    (GOOGLE, "Tensor", re.compile(r"\btensor\b", re.IGNORECASE)),
    (UNISOC, "Unisoc T", re.compile(r"^t\d{3}\b", re.IGNORECASE)),
    (UNISOC, "RDA", re.compile(r"^rda\s?\d{4}", re.IGNORECASE)),
    (ALLWINNER, "Allwinner A", re.compile(r"^a\d{2,3}[a-z]?\b", re.IGNORECASE)),
    (ALLWINNER, "Allwinner T", re.compile(r"^t\d{3}\b", re.IGNORECASE)),
    (APPLE, "A-series", re.compile(r"^a\d{2}\b", re.IGNORECASE)),
    (APPLE, "M-series", re.compile(r"^m\d\b", re.IGNORECASE)),
    (NVIDIA, "Tegra", re.compile(r"\btegra\b", re.IGNORECASE)),
    (INTEL, "Atom", re.compile(r"^(?:atom\s+)?z\d{4}[a-z]?\b", re.IGNORECASE)),
    (INTEL, "Merrifield", re.compile(r"^merrifield\b", re.IGNORECASE)),
    (TEXAS_INSTRUMENTS, "OMAP", re.compile(r"^omap\d+\b", re.IGNORECASE)),
)
_INTEL_PREFIX = re.compile(r"^(?:byt|byzt)\s+", re.IGNORECASE)
_QUALCOMM_PREFIX = re.compile(r"^qti\s+", re.IGNORECASE)
_ASR_PREFIX = re.compile(r"^asr\s*", re.IGNORECASE)
_NOISE = re.compile(r"\([^)]*\)|\bprocessor\b|\bchipset\b|\bsoc\b", re.IGNORECASE)


@dataclass(frozen=True)
class NormalizedChipset:
    vendor: str
    family: str
    name: str
    slug: str

    @property
    def display_name(self) -> str:
        return f"{self.vendor} {self.name}".strip()


def normalize_chipset(raw: str | None) -> NormalizedChipset | None:
    """Return the normalised vendor/family/name for raw chipset text."""
    text = re.sub(r"\s+", " ", (raw or "").strip())[:MAX_RAW_LENGTH]
    if not text:
        return None
    cleaned = re.sub(r"\s+", " ", _NOISE.sub(" ", text)).strip(" -,/")
    if not cleaned:
        cleaned = text
    vendor = ""
    for label, pattern in _VENDOR_PATTERNS:
        if pattern.search(cleaned):
            vendor = label
            break
    if not vendor:
        # Not an identified phone/tablet SoC part from the supported vendors.
        return None
    name = _VENDOR_PREFIX.sub("", cleaned).strip()
    if not name:
        name = cleaned
    if vendor == INTEL:
        name = _INTEL_PREFIX.sub("", name).strip()
        if re.fullmatch(r"z\d{4}[a-z]?", name, re.IGNORECASE):
            name = f"Atom {name}"
    if vendor == QUALCOMM:
        name = _QUALCOMM_PREFIX.sub("", name).strip()
    if vendor == ASR:
        name = _ASR_PREFIX.sub("", name).strip()
    if vendor == MARVELL and name.casefold() == "px986":
        name = "PXA986"
    if vendor == NVIDIA and name.casefold() == "tegra":
        return None
    family = ""
    for family_vendor, label, pattern in _FAMILY_PATTERNS:
        if family_vendor == vendor and pattern.search(name):
            family = label
            break
    slug = slugify(f"{vendor} {name}")[:160]
    if not slug:
        return None
    return NormalizedChipset(vendor=vendor, family=family, name=name[:128], slug=slug)


def canonical_vendor(label: str | None) -> str:
    """The supported vendor label for a stored vendor/chipset label, or ``""``.

    Accepts the canonical labels, aliases such as ``Spreadtrum`` or ``RDA`` (a
    Unisoc-owned label) and falls back to pattern matching on the text.
    """
    text = re.sub(r"\s+", " ", (label or "").strip()).lower()
    if not text:
        return ""
    alias = _VENDOR_ALIASES.get(text)
    if alias:
        return alias
    for canonical in SUPPORTED_CHIPSET_VENDORS:
        if canonical.lower() == text:
            return canonical
    return vendor_for(label)


def resolve_chipset_vendor(label: str | None):
    """Return the canonical vendor row for a supported or requested vendor label."""
    from .models import ChipsetVendor

    text = re.sub(r"\s+", " ", (label or "").strip())[:64]
    if not text:
        raise ValueError("A chipset vendor name is required.")
    name = canonical_vendor(text) or text
    aliases = sorted(
        alias
        for alias, canonical in _VENDOR_ALIASES.items()
        if canonical == name and alias.casefold() != name.casefold()
    )
    if text.casefold() != name.casefold() and text not in aliases:
        aliases.append(text)
    base_slug = slugify(name)[:72]
    if not base_slug:
        raise ValueError("A chipset vendor name must contain letters or numbers.")
    slug = base_slug
    suffix = 2
    while ChipsetVendor.objects.filter(slug=slug).exclude(name=name).exists():
        slug = f"{base_slug[: 79 - len(str(suffix))]}-{suffix}"
        suffix += 1
    vendor, _created = ChipsetVendor.objects.get_or_create(
        name=name,
        defaults={
            "slug": slug,
            "aliases": aliases,
            "os_family": "ios" if name == APPLE else "android",
        },
    )
    if aliases:
        known = {value.casefold() for value in vendor.aliases}
        additions = [value for value in aliases if value.casefold() not in known]
        if additions:
            vendor.aliases = [*vendor.aliases, *additions]
            vendor.save(update_fields=["aliases", "updated_at"])
    return vendor


def is_supported_vendor(label: str | None) -> bool:
    """True when the vendor label belongs to the phone/tablet SoC allow-list."""
    return bool(canonical_vendor(label))


def create_chipset_record(*, vendor: str, **values: Any) -> Chipset:
    """Create one chipset while resolving its canonical vendor record."""
    from .models import Chipset

    return Chipset.objects.create(vendor=resolve_chipset_vendor(vendor), **values)


def vendor_for(raw: str | None) -> str:
    """Vendor label used for tool compatibility matching (empty when unknown)."""
    normalized = normalize_chipset(raw)
    return normalized.vendor if normalized else ""


def _remember_alias(chipset: Any, raw: str) -> None:
    alias = re.sub(r"\s+", " ", raw.strip())[:MAX_RAW_LENGTH]
    known = {chipset.display_name.lower(), chipset.name.lower()} | {
        str(item).lower() for item in chipset.aliases
    }
    if alias and alias.lower() not in known:
        chipset.aliases = [*chipset.aliases, alias]
        chipset.save(update_fields=["aliases", "updated_at"])


def resolve_chipset(raw: str | None, *, create: bool = True):
    """Find (or create) the Chipset row for raw chipset text."""
    from .models import Chipset

    normalized = normalize_chipset(raw)
    if normalized is None:
        return None
    raw_text = (raw or "").strip()
    chipset = (
        Chipset.objects.select_related("vendor").filter(slug=normalized.slug).first()
    )
    if chipset is None:
        lowered = raw_text.lower()
        for candidate in Chipset.objects.select_related("vendor").filter(
            vendor__name=normalized.vendor
        ):
            if lowered in {str(alias).lower() for alias in candidate.aliases}:
                chipset = candidate
                break
    if chipset is None:
        if not create:
            return None
        try:
            with transaction.atomic():
                chipset = create_chipset_record(
                    vendor=normalized.vendor,
                    family=normalized.family,
                    name=normalized.name,
                    slug=normalized.slug,
                )
        except IntegrityError:
            chipset = Chipset.objects.get(slug=normalized.slug)
    _remember_alias(chipset, raw_text)
    return chipset


def sync_chipset_reference(
    instance: Any, save_kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Keep ``chipset_ref`` aligned with ``chipset`` text before a save.

    Returns the save kwargs, widening ``update_fields`` when the reference changes
    so partial saves persist the resolved chipset.
    """
    update_fields = save_kwargs.get("update_fields")
    if update_fields is not None and not {"chipset", "chipset_ref"} & set(
        update_fields
    ):
        return save_kwargs
    if instance.chipset:
        resolved = resolve_chipset(instance.chipset)
        if resolved is not None and instance.chipset_ref_id != resolved.pk:
            instance.chipset_ref = resolved
        elif resolved is None:
            instance.chipset_ref = None
    elif instance.chipset_ref_id:
        max_length = type(instance)._meta.get_field("chipset").max_length
        instance.chipset = instance.chipset_ref.display_name[:max_length]
    if update_fields is not None:
        save_kwargs = {
            **save_kwargs,
            "update_fields": [*update_fields, "chipset", "chipset_ref"],
        }
    return save_kwargs
