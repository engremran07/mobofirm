"""Device catalogue seed data: chipsets, brands, models, flashing tools and guides."""

from __future__ import annotations

from .apple import APPLE as APPLE_BRAND
from .catalog_1 import BRANDS_PART_1
from .catalog_2 import BRANDS_PART_2
from .catalog_3 import BRANDS_PART_3
from .chipsets import CHIPSETS, CHIPSETS_BY_KEY, PLATFORM_COVERAGE_KEYS
from .oem_usb_drivers import OEM_USB_DRIVER_SEEDS
from .tools import GUIDES, TOOL_CATEGORIES, TOOLS
from .types import BrandSeed

BRANDS: tuple[BrandSeed, ...] = (*BRANDS_PART_1, *BRANDS_PART_2, *BRANDS_PART_3)

__all__ = [
    "APPLE_BRAND",
    "BRANDS",
    "CHIPSETS",
    "CHIPSETS_BY_KEY",
    "GUIDES",
    "OEM_USB_DRIVER_SEEDS",
    "PLATFORM_COVERAGE_KEYS",
    "TOOLS",
    "TOOL_CATEGORIES",
]
