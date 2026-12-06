"""
Chipset-aware tool matching service.

Recommends correct flashing tools from a device's brand, chipset, and guide type and
prevents wrong recommendations like Odin for Alcatel, SP Flash Tool for a Qualcomm
phone or any Android tool for an iPhone. Only smartphone and tablet SoC vendors (Apple
included) are known here; the package formats and their tools live in
:mod:`apps.firmwares.package_formats`, and catalog tool queries in
:mod:`apps.firmwares.driver_catalog`.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .package_formats import APPLE_TOOLS

if TYPE_CHECKING:
    from .models import Model

logger = logging.getLogger(__name__)

# ── Known device chipsets ────────────────────────────────────────────
# Maps (brand_name_lower, model_name_lower) → real chipset string.
# Used to populate empty Model.chipset fields.

KNOWN_CHIPSETS: dict[tuple[str, str], str] = {
    # Apple
    ("apple", "iphone 15 pro max"): "Apple A17 Pro",
    # Asus
    ("asus", "rog phone 9 fe"): "Qualcomm Snapdragon 8 Gen 3",
    # Alcatel
    ("alcatel", "1"): "MediaTek MT6739",
    ("alcatel", "5"): "MediaTek MT6750",
    ("alcatel", "5v"): "MediaTek MT6739",
    ("alcatel", "7"): "MediaTek MT6763 (Helio P23)",
    ("alcatel", "tetra"): "Qualcomm Snapdragon 210",
    # Acer phones
    ("acer", "liquid z6"): "MediaTek MT6737",
    ("acer", "liquid z6 plus"): "MediaTek MT6750",
    ("acer", "acerone liquid s162e4"): "MediaTek MT6739",
    ("acer", "acerone liquid s262f5"): "MediaTek MT6739",
    ("acer", "acerone liquid s272e4"): "MediaTek MT6739",
    # Acer tablets
    ("acer", "iconia a14"): "MediaTek MT8167",
    ("acer", "iconia a16"): "MediaTek MT8167",
    ("acer", "iconia v11"): "MediaTek MT8167",
    ("acer", "iconia v12"): "MediaTek MT8163",
    ("acer", "iconia x12"): "MediaTek MT8176",
    ("acer", "iconia x14"): "MediaTek MT8176",
    ("acer", "iconia talk s"): "MediaTek MT8735P",
    ("acer", "iconia tab 10 a3-a40"): "MediaTek MT8163",
    ("acer", "chromebook tab 10"): "Rockchip OP1 (RK3399)",
    ("acer", "super zx"): "Qualcomm Snapdragon 680",
    ("acer", "super zx pro"): "Qualcomm Snapdragon 778G",
}

# ── Brand-restricted tools ──────────────────────────────────────────
# Tools that only work with specific brands, regardless of chipset.

BRAND_RESTRICTED_TOOLS: dict[str, list[str]] = {
    "odin": ["Samsung"],
    "samsung frija": ["Samsung"],
    "samsung frp helper": ["Samsung"],
    "miflash tool": ["Xiaomi", "Redmi", "Poco"],
    "mi unlock tool": ["Xiaomi", "Redmi", "Poco"],
    "xiaomitool v2": ["Xiaomi", "Redmi", "Poco"],
}
for _apple_tool in APPLE_TOOLS:
    BRAND_RESTRICTED_TOOLS[_apple_tool.name.lower()] = ["Apple"]

# ── Brands that are not Android phone/tablet makers ─────────────────
# iPhone and iPad are restored with Apple's own tools, never the Android ones.

NON_ANDROID_BRANDS = {"Apple"}

_FAMILY_BY_VENDOR = {
    "Apple": "Apple",
    "MediaTek": "MediaTek",
    "Qualcomm": "Qualcomm",
    "Samsung": "Samsung Exynos",
    "Unisoc": "Unisoc",
    "Rockchip": "Rockchip",
    "Allwinner": "Allwinner",
    "Google": "Google Tensor",
    "HiSilicon": "Kirin",
}


def get_chipset_family(chipset: str) -> str:
    """Extract chipset family name from a full chipset string.

    Only smartphone/tablet SoC vendors are recognised; anything else is ``""``.

    >>> get_chipset_family("MediaTek MT6739")
    'MediaTek'
    >>> get_chipset_family("Qualcomm Snapdragon 8 Gen 3")
    'Qualcomm'
    >>> get_chipset_family("Allwinner A133")
    'Allwinner'
    """
    from .chipsets import vendor_for

    return _FAMILY_BY_VENDOR.get(vendor_for(chipset), "")


def resolve_chipset(brand_name: str, model_name: str) -> str:
    """Return the chipset of a known device, or ``""`` when it is unknown.

    A brand's usual chipset vendor is never assumed: brands ship devices on several
    vendors, and a guessed vendor would recommend the wrong flashing tool.
    """
    key = (brand_name.lower().strip(), model_name.lower().strip())
    return KNOWN_CHIPSETS.get(key, "")


def model_chipset_text(model: Model | None) -> str:
    """The model's primary chipset: its canonical record, else the catalogued text."""
    if model is None:
        return ""
    if model.chipset_ref is not None:
        return model.chipset_ref.display_name
    return model.chipset


def is_tool_compatible(tool_name: str, brand_name: str) -> bool:
    """Check if a specific tool is compatible with a brand.

    Checks the brand restrictions and non-Android brands.
    """
    tool_lower = tool_name.lower().strip()

    # Check brand restriction
    restricted_brands = BRAND_RESTRICTED_TOOLS.get(tool_lower)
    if restricted_brands:
        return brand_name.strip().lower() in {
            brand.lower() for brand in restricted_brands
        }

    # Apple devices don't use the Android flashing tools
    return brand_name.strip().lower() not in {
        brand.lower() for brand in NON_ANDROID_BRANDS
    }


def get_primary_flash_tool_name(brand_name: str, chipset: str) -> str:
    """Get the name of the PRIMARY flash tool for a brand+chipset.

    Used for inline text references in blog posts.
    """
    family = get_chipset_family(chipset)
    brand_lower = brand_name.lower()

    if brand_name in NON_ANDROID_BRANDS:
        return APPLE_TOOLS[0].name
    if brand_lower == "samsung":
        return "Odin"
    if brand_lower in ("xiaomi", "redmi", "poco"):
        return "MiFlash Tool"

    # Chipset-based primary tools
    chipset_tools: dict[str, str] = {
        "MediaTek": "SP Flash Tool",
        "Qualcomm": "QFIL",
        "Unisoc": "SPD Flash Tool",
        "Samsung Exynos": "Odin",
        "Rockchip": "RKDevTool",
        "Allwinner": "PhoenixSuit",
        "Kirin": "HiSuite",
    }
    return chipset_tools.get(family, "ADB & Fastboot")


def get_tool_list_text(brand_name: str, chipset: str) -> str:
    """Get a human-readable tool list for inline text in blog posts.

    Returns something like "SP Flash Tool or MCT MediaTek Client Tool"
    instead of the wrong "SP Flash Tool, Odin, or QFIL".
    """
    family = get_chipset_family(chipset)
    brand_lower = brand_name.lower()

    if brand_name in NON_ANDROID_BRANDS:
        return (
            "Finder or the Apple Devices app (iTunes on older Windows), "
            "or Apple Configurator 2"
        )
    if brand_lower == "samsung":
        return "Odin or Samsung Frija"
    if brand_lower in ("xiaomi", "redmi", "poco"):
        return "MiFlash Tool or XiaomiTool V2"

    family_tools: dict[str, str] = {
        "MediaTek": "SP Flash Tool or MCT MediaTek Client Tool",
        "Qualcomm": "QFIL (Qualcomm Flash Image Loader) or QPST",
        "Unisoc": "SPD Flash Tool or SPD Upgrade Tool",
        "Samsung Exynos": "Odin",
        "Rockchip": "RKDevTool or ADB & Fastboot",
        "Allwinner": "PhoenixSuit or LiveSuit",
        "Google Tensor": "ADB & Fastboot",
        "Kirin": "HiSuite or ADB & Fastboot",
    }
    return family_tools.get(family, "ADB & Fastboot")


def get_guide_tools_for_template(
    guide_type: str,
    brand_name: str,
    chipset: str,
) -> list[str]:
    """Get ordered tool names for a guide template by type.

    Returns the RIGHT tools for the guide's purpose + device.
    """
    family = get_chipset_family(chipset)
    brand_lower = brand_name.lower()
    primary = get_primary_flash_tool_name(brand_name, chipset)

    if brand_name in NON_ANDROID_BRANDS:
        if guide_type in ("stock_flash", "downgrade", "repair", "recovery"):
            return [tool.name for tool in APPLE_TOOLS[:3]]
        return []
    base: list[str] = ["ADB & Fastboot"]

    if guide_type in ("stock_flash", "downgrade", "repair"):
        tools = [primary]
        if family == "MediaTek":
            tools.append("MCT MediaTek Client Tool")
        tools.extend(base)
        return tools

    if guide_type == "custom_rom":
        return ["TWRP (Team Win Recovery Project)", "Magisk"] + base

    if guide_type == "unlock_bootloader":
        if brand_lower in ("xiaomi", "redmi", "poco"):
            return ["Mi Unlock Tool"] + base
        return base

    if guide_type == "root":
        return ["Magisk"] + base

    if guide_type == "recovery":
        return ["TWRP (Team Win Recovery Project)"] + base

    if guide_type == "frp_bypass":
        frp_tools: list[str] = []
        if brand_lower == "samsung":
            frp_tools.append("Samsung FRP Helper")
        frp_tools.extend(["UMT (Ultimate Multi Tool)", "UnlockTool"])
        return frp_tools

    # General fallback
    return [primary] + base
