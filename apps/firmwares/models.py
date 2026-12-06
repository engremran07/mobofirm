from __future__ import annotations

import uuid
from collections.abc import Iterable
from importlib import import_module
from typing import TYPE_CHECKING, ClassVar

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import models
from django.db.models import Q
from django.db.models.fields.files import FieldFile
from django.db.models.functions import Lower, Upper
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import TimestampedModel

from .constants import MAIN_CATEGORIES, RESERVED_BRAND_SLUGS
from .package_formats import (
    FirmwarePackageFormat,
    device_format_error,
    tool_for_format,
)
from .references import ref_kwargs
from .shortener_constants import ShortenerOverride
from .variant_rules import normalize_variant_code, normalize_variant_codes

if TYPE_CHECKING:
    from django.db.models.fields.related_descriptors import RelatedManager


class FirmwareSourceType(models.TextChoices):
    STORED = "stored", "Stored file"
    EXTERNAL = "external", "External download"


class AccessTier(models.TextChoices):
    FREE = "free", "Free"
    PAID = "paid", "Paid"
    FEATURED = "featured", "Featured"


PRICE_CURRENCY = "USD"
MAX_CATALOG_IMAGE_BYTES = 2 * 1024 * 1024
MAX_FIRMWARE_FILE_SIZE_BYTES = 2**63 - 1


def is_verified_file_size(value: object) -> bool:
    """Return whether ``value`` is a usable firmware size: whole bytes, above zero."""
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 < value <= MAX_FIRMWARE_FILE_SIZE_BYTES
    )


def _normalized_codes(values: object) -> set[str]:
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)):
        return set()
    return set(
        normalize_variant_codes(value for value in values if isinstance(value, str))
    )


def validate_catalog_image_size(value: FieldFile | UploadedFile) -> None:
    """Keep uploaded catalogue images bounded without re-reading stored files."""
    if not getattr(value, "_committed", False):
        size = value.size
        if size is None or size > MAX_CATALOG_IMAGE_BYTES:
            raise ValidationError(
                "Catalogue image size must be known and no larger than 2 MiB."
            )


def price_constraint(name: str) -> models.CheckConstraint:
    """An approved price exists only for paid files and is always positive."""
    return models.CheckConstraint(
        condition=Q(approved_price__isnull=True)
        | (Q(access_tier=AccessTier.PAID) & Q(approved_price__gt=0)),
        name=name,
    )


class TieredAccess(models.Model):
    """Access tier and price contract shared by pending and published firmware.

    ``proposed_price`` is the uploader's suggestion; only staff set
    ``approved_price`` (the price a purchase is charged at).
    """

    access_tier = models.CharField(
        max_length=16,
        choices=AccessTier.choices,
        default=AccessTier.FREE,
        help_text="Free for everyone, paid per file, or featured for plan holders",
    )
    proposed_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Price suggested by an approved seller (paid files only)",
    )
    approved_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Price set by staff; a paid file is not purchasable until set",
    )
    price_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="%(class)s_price_reviews",
    )
    price_reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    @property
    def is_free(self) -> bool:
        return self.access_tier == AccessTier.FREE

    @property
    def is_paid(self) -> bool:
        return self.access_tier == AccessTier.PAID

    @property
    def is_featured(self) -> bool:
        return self.access_tier == AccessTier.FEATURED

    @property
    def tier_label(self) -> str:
        if self.access_tier == AccessTier.PAID:
            if self.approved_price is None:
                return "Paid · price pending"
            return f"Paid · {PRICE_CURRENCY} {self.approved_price:.2f}"
        if self.access_tier == AccessTier.FEATURED:
            return "Featured · members"
        return "Free"


def source_constraint(name: str) -> models.CheckConstraint:
    """Exactly one of a stored file path or an external URL describes the file."""
    return models.CheckConstraint(
        condition=(
            Q(source_type=FirmwareSourceType.STORED)
            & ~Q(stored_file_path="")
            & Q(external_url="")
        )
        | (
            Q(source_type=FirmwareSourceType.EXTERNAL)
            & Q(stored_file_path="")
            & ~Q(external_url="")
        ),
        name=name,
    )


class Timestamped(TimestampedModel):
    """Firmware timestamp fields backed by the shared core model mixin."""

    class Meta(TimestampedModel.Meta):
        abstract = True


def _validate_tier_fields(instance) -> None:
    """Admin/form validation of the access tier and price combination."""
    if instance.access_tier not in AccessTier.values:
        raise ValidationError("Unsupported access tier.")
    price = instance.approved_price
    if instance.access_tier != AccessTier.PAID and price is not None:
        raise ValidationError("Only paid files can have an approved price.")
    if price is not None and price <= 0:
        raise ValidationError("The approved price must be greater than zero.")


def _validate_package_format(
    instance, *, variant, model, brand, chipset_text: str = ""
) -> None:
    """The package format must be generic or belong to the device's chipset vendor."""
    message = device_format_error(
        instance.package_format,
        variant=variant,
        model=model,
        brand=brand,
        chipset_text=chipset_text,
    )
    if message:
        raise ValidationError({"package_format": message})


def _validate_source_fields(instance) -> None:
    """Admin/form validation of the stored-vs-external source fields."""
    from .sources import validate_external_url

    if not is_verified_file_size(instance.file_size):
        raise ValidationError(
            {"file_size": "Enter the verified file size in bytes (greater than zero)."}
        )
    if instance.source_type == FirmwareSourceType.EXTERNAL:
        if instance.stored_file_path:
            raise ValidationError("External firmware must not have a stored file path.")
        instance.external_url = validate_external_url(instance.external_url)
    else:
        if instance.external_url:
            raise ValidationError("Stored firmware must not have an external URL.")
        if not instance.stored_file_path:
            raise ValidationError("Stored firmware requires a stored file path.")


class Brand(Timestamped):
    firmware_count: int  # public firmware total, set by catalogue listing views

    name = models.CharField(max_length=128, unique=True)
    slug = models.SlugField(max_length=140, unique=True)
    logo_url = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="Brand logo URL (SVG preferred)",
    )
    logo_upload = models.ImageField(
        upload_to="brands/logos/",
        blank=True,
        validators=[validate_catalog_image_size],
        help_text="Upload a brand logo (2 MiB maximum).",
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text="Brief description about the brand and its firmware",
    )
    website_url = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="Official brand website URL",
    )
    is_featured = models.BooleanField(
        default=False, help_text="Show prominently on device catalog page"
    )
    shortener_mode = models.CharField(
        max_length=16,
        choices=ShortenerOverride.choices,
        default=ShortenerOverride.INHERIT,
        help_text=(
            "How shared external download links of this brand are shortened. "
            "Inherit uses the global link shortener setting."
        ),
    )

    class Meta(Timestamped.Meta):
        ordering: ClassVar[list[str]] = ["name"]
        verbose_name = "Brand"
        verbose_name_plural = "Brands"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~Q(slug__in=RESERVED_BRAND_SLUGS),
                name="brand_slug_not_reserved",
            )
        ]

    def __str__(self):
        return self.name


class ChipsetVendor(Timestamped):
    """Canonical silicon vendor shared by chipsets, tools, and package formats."""

    name = models.CharField(max_length=64, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    aliases = models.JSONField(default=list, blank=True)
    os_family = models.CharField(max_length=32, blank=True, default="android")
    default_flash_mode = models.CharField(max_length=64, blank=True, default="")
    logo_url = models.URLField(max_length=500, blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta(Timestamped.Meta):
        ordering: ClassVar[list[str]] = ["name"]

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        from django.urls import reverse

        return reverse("firmwares:chipset_vendor_detail", kwargs={"slug": self.slug})


class Chipset(Timestamped):
    """A system-on-chip that models and variants reference and tools support."""

    vendor = models.ForeignKey(
        ChipsetVendor,
        on_delete=models.PROTECT,
        related_name="chipsets",
    )
    family = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Product family, e.g. Helio, Snapdragon, Dimensity",
    )
    name = models.CharField(max_length=128, help_text="e.g. Helio G100 Ultra")
    slug = models.SlugField(max_length=160, unique=True)
    aliases = models.JSONField(
        default=list,
        blank=True,
        help_text="Alternate spellings that resolve to this chipset",
    )
    description = models.TextField(blank=True, default="")

    class Meta(Timestamped.Meta):
        ordering: ClassVar[list[str]] = ["vendor__name", "name"]
        verbose_name = "Chipset"
        verbose_name_plural = "Chipsets"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["vendor", "name"], name="chipset_vendor_name_unique"
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["vendor", "family"], name="chipset_vendor_idx")
        ]

    def __str__(self) -> str:
        return self.display_name

    @property
    def display_name(self) -> str:
        return f"{self.vendor.name} {self.name}".strip()


class Model(Timestamped):
    if TYPE_CHECKING:
        variants: RelatedManager[Variant]

    firmware_count: int  # public firmware total, set by catalogue listing views

    MODEL_STATUS_CHOICES: ClassVar[list[tuple[str, str]]] = [
        ("available", "Available"),
        ("discontinued", "Discontinued"),
        ("upcoming", "Upcoming"),
        ("rumored", "Rumored"),
    ]

    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="models")
    brand_id: int
    name = models.CharField(
        max_length=128, help_text="Device model name (e.g., Galaxy S23)"
    )
    slug = models.SlugField(max_length=160)

    # Marketing & identification
    marketing_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Official marketing name (e.g., Samsung Galaxy S23 Ultra)",
    )
    codename = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Internal codename (e.g., spinel, shiba, SM-S911B)",
    )
    model_code = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Primary model code (e.g., SM-S911B)",
    )
    model_codes = models.JSONField(
        default=list,
        blank=True,
        help_text='All variant model codes (e.g., ["2510DRA23G", "2510DRA23E"])',
    )
    variant_codes = models.JSONField(
        default=list,
        blank=True,
        help_text="Normalized manufacturer codes for this chipset-specific model.",
    )
    also_known_as = models.TextField(
        blank=True,
        default="",
        help_text="Alternate names, comma-separated (e.g., POCO C81 Pro, Redmi A7 Pro)",
    )
    description = models.TextField(
        blank=True, default="", help_text="Model description for SEO"
    )

    # Device image
    image_url = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="Device photo URL",
    )
    image_upload = models.ImageField(
        upload_to="models/devices/",
        blank=True,
        validators=[validate_catalog_image_size],
        help_text="Upload a device photo (2 MiB maximum).",
    )

    # Core specifications
    chipset = models.CharField(
        max_length=256,
        blank=True,
        default="",
        help_text="Primary chipset (e.g., Mediatek Helio G100 Ultra (6nm))",
    )
    chipset_ref = models.ForeignKey(
        Chipset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="models",
        help_text="Normalised chipset record resolved from the chipset text",
    )
    chipset_ref_id: int | None
    cpu = models.CharField(
        max_length=256,
        blank=True,
        default="",
        help_text="CPU description (e.g., Octa-core 2x2.2 GHz Cortex-A76)",
    )
    gpu = models.CharField(
        max_length=256,
        blank=True,
        default="",
        help_text="GPU description (e.g., Mali-G57 MC2)",
    )
    network_technology = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Network type (e.g., GSM / HSPA / LTE / 5G)",
    )
    os_version = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Launch OS version (e.g., Android 15, HyperOS 2)",
    )

    # Hardware specs
    ram_options = models.JSONField(
        default=list,
        blank=True,
        help_text='RAM options in GB (e.g., ["4GB", "6GB", "8GB", "12GB"])',
    )
    storage_options = models.JSONField(
        default=list,
        blank=True,
        help_text='Storage options (e.g., ["64GB", "128GB", "256GB", "512GB"])',
    )
    colors = models.JSONField(
        default=list,
        blank=True,
        help_text='Available colors (e.g., ["Black", "Forest Green", "Glacier Blue"])',
    )
    display_size = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text='Display size (e.g., 6.67")',
    )
    battery = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Battery capacity (e.g., 5160 mAh)",
    )
    dimensions = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Dimensions (e.g., 164 x 75.7 x 7.8 mm)",
    )
    weight = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Weight (e.g., 190 g)",
    )

    # Availability
    release_date = models.DateField(
        null=True, blank=True, help_text="Official release date"
    )
    announced_date = models.DateField(
        null=True, blank=True, help_text="Announcement date"
    )
    status = models.CharField(
        max_length=20,
        choices=MODEL_STATUS_CHOICES,
        default="available",
        help_text="Market availability status",
    )
    regions = models.JSONField(
        default=list,
        blank=True,
        help_text='Regions with firmware availability (e.g., ["China", "Global", "EEA"])',
    )
    is_active = models.BooleanField(
        default=True, help_text="Is this model still supported?"
    )

    class Meta(Timestamped.Meta):
        unique_together = ("brand", "slug")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["brand", "is_active"], name="model_brand_active_idx"),
            models.Index(fields=["model_code"], name="model_code_idx"),
            models.Index(fields=["codename"], name="model_codename_idx"),
            models.Index(fields=["status"], name="model_status_idx"),
            models.Index(fields=["chipset"], name="model_chipset_idx"),
        ]

    def __str__(self):
        if self.codename:
            return f"{self.brand}/{self.name} ({self.codename})"
        return f"{self.brand}/{self.name}"

    def clean(self) -> None:
        """Reject codes already claimed by another active model for this brand."""
        super().clean()
        own_codes = _normalized_codes(self.variant_codes)
        own_codes.update(_normalized_codes(self.model_codes))
        own_codes.update(_normalized_codes(self.model_code))
        self.validate_variant_code_ownership(own_codes)

    def validate_variant_code_ownership(
        self, codes: Iterable[str], *, field_name: str = "variant_codes"
    ) -> None:
        """Check candidate manufacturer codes against other active models."""
        own_codes = set(normalize_variant_codes(codes))
        if not self.brand_id or not own_codes:
            return

        active_models = Model.objects.filter(
            brand_id=self.brand_id, is_active=True
        ).exclude(pk=self.pk)
        claimed_codes: set[str] = set()
        for variant_codes, model_code, model_codes in active_models.values_list(
            "variant_codes", "model_code", "model_codes"
        ).iterator(chunk_size=1000):
            claimed_codes.update(_normalized_codes(variant_codes))
            claimed_codes.update(_normalized_codes(model_codes))
            claimed_codes.update(_normalized_codes(model_code))

        variants = Variant.objects.filter(
            model__brand_id=self.brand_id, model__is_active=True
        )
        if self.pk:
            variants = variants.exclude(model_id=self.pk)
        for value in variants.values_list("model_code", flat=True).iterator(
            chunk_size=1000
        ):
            claimed_codes.update(_normalized_codes(value))

        duplicates = sorted(own_codes & claimed_codes)
        if duplicates:
            raise ValidationError(
                {
                    field_name: (
                        "These codes are already assigned to another active model "
                        f"for this brand: {', '.join(duplicates)}."
                    )
                }
            )

    def save(self, *args, **kwargs):
        from .chipsets import sync_chipset_reference

        variant_codes = normalize_variant_codes(
            [*self.variant_codes, self.model_code, *(self.model_codes or [])]
        )
        if variant_codes != self.variant_codes:
            self.variant_codes = variant_codes
            if kwargs.get("update_fields"):
                kwargs["update_fields"] = {*kwargs["update_fields"], "variant_codes"}
        if not self.slug:
            base_slug = slugify(variant_codes[0] if variant_codes else self.name)[:160]
            if not base_slug:
                raise ValidationError("The model needs a code or name for its slug.")
            slug = base_slug
            suffix = 2
            while (
                Model.objects.filter(brand_id=self.brand_id, slug=slug)
                .exclude(pk=self.pk)
                .exists()
            ):
                suffix_text = f"-{suffix}"
                slug = f"{base_slug[: 160 - len(suffix_text)]}{suffix_text}"
                suffix += 1
            self.slug = slug
            if kwargs.get("update_fields"):
                kwargs["update_fields"] = {*kwargs["update_fields"], "slug"}
        kwargs = sync_chipset_reference(self, kwargs)
        super().save(*args, **kwargs)

    @property
    def display_name(self) -> str:
        """Marketing name if available, else model name."""
        return self.marketing_name or self.name

    @property
    def all_model_codes_display(self) -> str:
        """Comma-separated model codes for display."""
        return ", ".join(self.variant_codes)


class Variant(Timestamped):
    model = models.ForeignKey(Model, on_delete=models.CASCADE, related_name="variants")
    model_id: int
    name = models.CharField(
        max_length=128, help_text="Variant name (e.g., Global, US, EU)"
    )
    slug = models.SlugField(max_length=160)
    model_code = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Manufacturer model code for this regional variant",
    )

    # Identification
    region = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Region code (e.g., SM, EU, US, CN)",
    )
    carrier = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Carrier or operator the variant is locked to (e.g., Verizon)",
    )
    board_id = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Board ID for hardware identification",
    )

    # Chipset information
    chipset = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Primary chipset (e.g., Snapdragon 8 Gen 2)",
    )
    chipset_ref = models.ForeignKey(
        Chipset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="variants",
        help_text="Normalised chipset record resolved from the chipset text",
    )
    chipset_ref_id: int | None

    # Specifications
    ram_options = models.JSONField(
        default=list,
        blank=True,
        help_text="Available RAM options (e.g., [4, 6, 8, 12])",
    )
    storage_options = models.JSONField(
        default=list,
        blank=True,
        help_text="Available storage options (e.g., [64, 128, 256, 512])",
    )

    # Status
    is_active = models.BooleanField(
        default=True, help_text="Is this variant still supported?"
    )

    class Meta(Timestamped.Meta):
        unique_together = ("model", "slug")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                "model",
                Lower("model_code"),
                condition=~Q(model_code=""),
                name="variant_model_code_unique_ci",
                violation_error_message=(
                    "Another variant of this model already uses this code "
                    "(codes are compared ignoring case)."
                ),
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["model", "is_active"], name="variant_model_active_idx"
            ),
            models.Index(Upper("model_code"), name="variant_model_code_upper_idx"),
            models.Index(fields=["chipset"], name="variant_chipset_idx"),
            models.Index(fields=["region"], name="variant_region_idx"),
        ]

    def __str__(self):
        return f"{self.model}/{self.name}"

    def clean(self) -> None:
        """Normalise the code before the uniqueness constraints are checked."""
        super().clean()
        self.model_code = normalize_variant_code(self.model_code)
        if self.model_id:
            self.model.validate_variant_code_ownership(
                [self.model_code], field_name="model_code"
            )

    def save(self, *args, **kwargs):
        from .chipsets import sync_chipset_reference

        self.model_code = normalize_variant_code(self.model_code)
        kwargs = sync_chipset_reference(self, kwargs)
        super().save(*args, **kwargs)


class BrandCreationRequest(Timestamped):
    name = models.CharField(max_length=128)
    details = models.TextField(
        blank=True, default="", max_length=1000, help_text="Why it is needed, links"
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="brand_creation_requests",
    )
    review_suggestion = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16,
        choices=[
            ("pending", "pending"),
            ("approved", "approved"),
            ("rejected", "rejected"),
        ],
        default="pending",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="brand_creation_reviews",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")

    class Meta(Timestamped.Meta):
        verbose_name = "Brand request"
        verbose_name_plural = "Brand requests (review)"
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                Lower("name"),
                condition=Q(status="pending"),
                name="brand_request_pending_name_unique",
            )
        ]

    def __str__(self) -> str:
        return f"Brand Request: {self.name}"


class ModelCreationRequest(Timestamped):
    brand = models.ForeignKey(
        Brand, on_delete=models.CASCADE, related_name="model_creation_requests"
    )
    name = models.CharField(max_length=128)
    model_code = models.CharField(max_length=64, blank=True, default="")
    chipset = models.ForeignKey(
        Chipset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="model_creation_requests",
        help_text="Optional chipset the requested model uses",
    )
    details = models.TextField(blank=True, default="", max_length=1000)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="model_creation_requests",
    )
    requested_by_id: int | None
    review_suggestion = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16,
        choices=[
            ("pending", "pending"),
            ("approved", "approved"),
            ("rejected", "rejected"),
        ],
        default="pending",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="model_creation_reviews",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")

    class Meta(Timestamped.Meta):
        verbose_name = "Model request"
        verbose_name_plural = "Model requests (review)"
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                "brand",
                "chipset",
                Lower("name"),
                condition=Q(status="pending") & Q(chipset__isnull=False),
                name="model_req_pending_chipset_unique",
            ),
            models.UniqueConstraint(
                "brand",
                Lower("name"),
                condition=Q(status="pending") & Q(chipset__isnull=True),
                name="model_req_pending_nochip_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"Model Request: {self.name}"


class VariantCreationRequest(Timestamped):
    model = models.ForeignKey(
        Model, on_delete=models.CASCADE, related_name="variant_creation_requests"
    )
    name = models.CharField(max_length=128, blank=True, default="")
    model_code = models.CharField(max_length=64, blank=True, default="")
    region = models.CharField(max_length=64, blank=True, default="")
    memory = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="RAM and storage, e.g. 8 GB / 256 GB",
    )
    carrier = models.CharField(max_length=64, blank=True, default="")
    details = models.TextField(blank=True, default="", max_length=1000)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="variant_creation_requests",
    )
    review_suggestion = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16,
        choices=[
            ("pending", "pending"),
            ("approved", "approved"),
            ("rejected", "rejected"),
        ],
        default="pending",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="variant_creation_reviews",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")

    class Meta(Timestamped.Meta):
        verbose_name = "Variant request"
        verbose_name_plural = "Variant requests (review)"
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                "model",
                Lower("name"),
                condition=Q(status="pending"),
                name="variant_request_pending_name_unique",
            ),
            models.UniqueConstraint(
                "model",
                Lower("model_code"),
                condition=Q(status="pending") & ~Q(model_code=""),
                name="variant_request_pending_code_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"Variant Request: {self.name}"


class ChipsetCreationRequest(Timestamped):
    vendor = models.CharField(max_length=64, help_text="e.g. MediaTek, Qualcomm")
    name = models.CharField(max_length=128, help_text="e.g. Helio G100 Ultra")
    family = models.CharField(max_length=64, blank=True, default="")
    aliases = models.JSONField(default=list, blank=True)
    details = models.TextField(blank=True, default="", max_length=1000)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="chipset_creation_requests",
    )
    review_suggestion = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16,
        choices=[
            ("pending", "pending"),
            ("approved", "approved"),
            ("rejected", "rejected"),
        ],
        default="pending",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="chipset_creation_reviews",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")

    class Meta(Timestamped.Meta):
        verbose_name = "Chipset request"
        verbose_name_plural = "Chipset requests (review)"
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                Lower("vendor"),
                Lower("name"),
                condition=Q(status="pending"),
                name="chipset_request_pending_name_unique",
            )
        ]

    def __str__(self) -> str:
        return f"Chipset Request: {self.vendor} {self.name}"


class PendingFirmware(TieredAccess, Timestamped):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    original_file_name = models.CharField(max_length=255)
    source_type = models.CharField(
        max_length=16,
        choices=FirmwareSourceType.choices,
        default=FirmwareSourceType.STORED,
    )
    stored_file_path = models.CharField(max_length=500, blank=True, default="")
    external_url = models.URLField(max_length=500, blank=True, default="")
    file_size = models.BigIntegerField(null=True, blank=True)
    file_hash = models.CharField(max_length=256, blank=True, default="")
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="pending_firmwares_uploaded",
    )
    uploader_id: int | None
    uploaded_brand = models.ForeignKey(
        Brand,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pending_firmwares_brand",
    )
    uploaded_model = models.ForeignKey(
        Model,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pending_firmwares_model",
    )
    uploaded_variant = models.ForeignKey(
        Variant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pending_firmwares_variant",
    )
    variant_code = models.CharField(max_length=64, blank=True, default="")
    suggested_brand = models.CharField(max_length=128, blank=True, default="")
    suggested_model = models.CharField(max_length=128, blank=True, default="")
    suggested_variant = models.CharField(max_length=128, blank=True, default="")
    suggested_category = models.CharField(
        max_length=32, choices=MAIN_CATEGORIES, blank=True, default=""
    )
    suggested_subtype = models.CharField(max_length=64, blank=True, default="")
    package_format = models.CharField(
        max_length=32,
        choices=FirmwarePackageFormat.choices,
        default=FirmwarePackageFormat.UNKNOWN,
    )
    chipset = models.CharField(max_length=128, blank=True, default="")
    partitions = models.JSONField(default=list, blank=True)
    is_password_protected = models.BooleanField(default=False)
    encrypted_password = models.CharField(max_length=512, blank=True, default="")
    password_validation_status = models.CharField(
        max_length=32,
        choices=[("unknown", "unknown"), ("valid", "valid"), ("invalid", "invalid")],
        default="unknown",
    )
    extraction_status = models.CharField(
        max_length=32,
        choices=[("pending", "pending"), ("success", "success"), ("failed", "failed")],
        default="pending",
    )
    metadata = models.JSONField(default=dict, blank=True)
    admin_decision = models.CharField(
        max_length=32,
        choices=[
            ("pending", "pending"),
            ("approved", "approved"),
            ("rejected", "rejected"),
        ],
        default="pending",
    )
    admin_notes = models.TextField(blank=True, default="")
    category_locked = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pending_firmwares_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    routed_category = models.CharField(max_length=32, blank=True, default="")
    routed_object_id = models.UUIDField(null=True, blank=True)

    class Meta(TieredAccess.Meta, Timestamped.Meta):
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            source_constraint("pending_fw_exactly_one_source"),
            price_constraint("pending_fw_approved_price_paid_only"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["admin_decision", "-created_at"], name="pending_fw_decision_idx"
            )
        ]

    def __str__(self):
        return f"{self.original_file_name} ({self.id})"

    def save(self, *args, **kwargs):
        uploaded_variant = self.uploaded_variant
        code = ""
        if uploaded_variant is not None:
            code = normalize_variant_code(uploaded_variant.model_code)
        uploaded_model = self.uploaded_model
        if not code and uploaded_model is not None:
            code = normalize_variant_code(uploaded_model.model_code)
        if code and code != self.variant_code:
            self.variant_code = code
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "variant_code"}
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        _validate_source_fields(self)
        _validate_tier_fields(self)
        _validate_package_format(
            self,
            variant=self.uploaded_variant,
            model=self.uploaded_model,
            brand=self.uploaded_brand,
            chipset_text=self.chipset,
        )


class BaseFirmware(TieredAccess, Timestamped):
    objects = models.Manager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    original_file_name = models.CharField(max_length=255, help_text="Original filename")
    source_type = models.CharField(
        max_length=16,
        choices=FirmwareSourceType.choices,
        default=FirmwareSourceType.STORED,
        help_text="Whether the file is stored locally or hosted externally",
    )
    stored_file_path = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text="Storage path in system (stored files only)",
    )
    external_url = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="HTTPS download URL on an allowed host (external files only)",
    )
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="%(class)s_uploaded",
    )
    uploader_id: int | None

    # Hierarchy
    brand = models.ForeignKey(
        Brand, on_delete=models.SET_NULL, null=True, related_name="%(class)s_firmware"
    )
    brand_id: int | None
    model = models.ForeignKey(
        Model, on_delete=models.SET_NULL, null=True, related_name="%(class)s_firmware"
    )
    model_id: int | None
    variant = models.ForeignKey(
        Variant, on_delete=models.SET_NULL, null=True, related_name="%(class)s_firmware"
    )
    variant_id: int | None
    variant_code = models.CharField(max_length=64, blank=True, default="")

    # Technical details
    chipset = models.CharField(
        max_length=128, blank=True, default="", help_text="Chipset/Processor"
    )
    android_version = models.CharField(
        max_length=32, blank=True, default="", help_text="Android version (e.g., 14.0)"
    )
    security_patch = models.DateField(
        null=True, blank=True, help_text="Security patch date"
    )
    build_date = models.DateField(null=True, blank=True, help_text="Build date")
    build_number = models.CharField(
        max_length=128, blank=True, default="", help_text="Build number/version"
    )

    # File information
    file_size = models.BigIntegerField(
        null=True, blank=True, help_text="File size in bytes"
    )
    file_hash = models.CharField(
        max_length=256, blank=True, default="", help_text="SHA256 hash"
    )
    package_format = models.CharField(
        max_length=32,
        choices=FirmwarePackageFormat.choices,
        default=FirmwarePackageFormat.UNKNOWN,
        help_text="Package layout, distinct from firmware review/classification type",
    )

    # Structure
    partitions = models.JSONField(default=list, blank=True, help_text="Partition list")

    # Security
    is_password_protected = models.BooleanField(default=False)
    encrypted_password = models.CharField(max_length=512, blank=True, default="")

    # Metadata & tracking
    metadata = models.JSONField(
        default=dict, blank=True, help_text="Additional metadata"
    )
    download_count = models.PositiveIntegerField(default=0, help_text="Total downloads")
    view_count = models.PositiveIntegerField(default=0, help_text="Total views")

    # Status
    is_verified = models.BooleanField(
        default=False, help_text="Reviewed and approved for public listing"
    )
    is_active = models.BooleanField(default=True, help_text="Available for download")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="%(class)s_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta(TieredAccess.Meta, Timestamped.Meta):
        abstract = True

    def __str__(self) -> str:
        brand = self.brand.name if self.brand else "Unknown"
        model = self.model.name if self.model else "Unknown"
        return f"{brand}/{model} ({self.original_file_name})"

    def save(self, *args, **kwargs):
        variant = self.variant
        code = ""
        if variant is not None:
            code = normalize_variant_code(variant.model_code)
        model = self.model
        if not code and model is not None:
            code = normalize_variant_code(model.model_code)
        if code and code != self.variant_code:
            self.variant_code = code
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "variant_code"}
        super().save(*args, **kwargs)

    @property
    def is_external(self) -> bool:
        return self.source_type == FirmwareSourceType.EXTERNAL

    def clean(self):
        super().clean()
        _validate_source_fields(self)
        _validate_tier_fields(self)
        _validate_package_format(
            self,
            variant=self.variant,
            model=self.model,
            brand=self.brand,
            chipset_text=self.chipset,
        )

    @property
    def package_format_tool(self):
        """The flashing tool matching this package format (or ``None``)."""
        return tool_for_format(self.package_format)

    @property
    def download_tokens(self):
        return DownloadToken.objects.for_firmware(self)


def _firmware_meta_constraints(prefix: str) -> list:
    return [
        source_constraint(f"{prefix}_exactly_one_source"),
        price_constraint(f"{prefix}_approved_price_paid_only"),
        models.UniqueConstraint(
            fields=["variant", "original_file_name", "build_number"],
            condition=Q(variant__isnull=False),
            name=f"{prefix}_variant_file_build_unique",
        ),
    ]


class OfficialFirmware(BaseFirmware):
    class Meta(BaseFirmware.Meta):
        constraints = _firmware_meta_constraints("off")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["brand", "model", "variant"], name="off_hierarchy_idx"
            ),
            models.Index(fields=["chipset"], name="off_chipset_idx"),
            models.Index(fields=["android_version"], name="off_android_idx"),
            models.Index(fields=["is_verified", "is_active"], name="off_status_idx"),
            models.Index(fields=["-created_at"], name="off_created_idx"),
        ]


class EngineeringFirmware(BaseFirmware):
    subtype = models.CharField(max_length=128, blank=True, default="")

    class Meta(BaseFirmware.Meta):
        constraints = _firmware_meta_constraints("eng")
        verbose_name = "Service / Engineering firmware"
        verbose_name_plural = "Service / Engineering firmware"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["brand", "model", "variant"], name="eng_hierarchy_idx"
            ),
            models.Index(fields=["chipset"], name="eng_chipset_idx"),
            models.Index(fields=["android_version"], name="eng_android_idx"),
            models.Index(fields=["is_verified", "is_active"], name="eng_status_idx"),
            models.Index(fields=["-created_at"], name="eng_created_idx"),
        ]


class ReadbackFirmware(BaseFirmware):
    class Meta(BaseFirmware.Meta):
        constraints = _firmware_meta_constraints("rb")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["brand", "model", "variant"], name="rb_hierarchy_idx"),
            models.Index(fields=["chipset"], name="rb_chipset_idx"),
            models.Index(fields=["android_version"], name="rb_android_idx"),
            models.Index(fields=["is_verified", "is_active"], name="rb_status_idx"),
            models.Index(fields=["-created_at"], name="rb_created_idx"),
        ]


class ModifiedFirmware(BaseFirmware):
    subtype = models.CharField(max_length=64, blank=True, default="")

    class Meta(BaseFirmware.Meta):
        constraints = _firmware_meta_constraints("mod")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["brand", "model", "variant"], name="mod_hierarchy_idx"
            ),
            models.Index(fields=["chipset"], name="mod_chipset_idx"),
            models.Index(fields=["android_version"], name="mod_android_idx"),
            models.Index(fields=["is_verified", "is_active"], name="mod_status_idx"),
            models.Index(fields=["-created_at"], name="mod_created_idx"),
        ]


class OtherFirmware(BaseFirmware):
    subtype = models.CharField(max_length=128, blank=True, default="")

    class Meta(BaseFirmware.Meta):
        constraints = _firmware_meta_constraints("oth")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["brand", "model", "variant"], name="oth_hierarchy_idx"
            ),
            models.Index(fields=["chipset"], name="oth_chipset_idx"),
            models.Index(fields=["android_version"], name="oth_android_idx"),
            models.Index(fields=["is_verified", "is_active"], name="oth_status_idx"),
            models.Index(fields=["-created_at"], name="oth_created_idx"),
        ]


class UnclassifiedFirmware(BaseFirmware):
    reason = models.CharField(max_length=128, blank=True, default="")

    class Meta(BaseFirmware.Meta):
        constraints = _firmware_meta_constraints("unc")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["brand", "model", "variant"], name="unc_hierarchy_idx"
            ),
            models.Index(fields=["chipset"], name="unc_chipset_idx"),
            models.Index(fields=["android_version"], name="unc_android_idx"),
            models.Index(fields=["is_verified", "is_active"], name="unc_status_idx"),
            models.Index(fields=["-created_at"], name="unc_created_idx"),
        ]


# Import tracking models so Django registers them in app registry
import_module(".tracking_models", __package__)
# External download link shortener (settings, short codes, clicks, cache, audit).
import_module(".shortener_models", __package__)

# =============================================================================
# Firmware verification models
# =============================================================================


class TrustedTester(models.Model):
    """Community member authorized to submit firmware verification reports."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="trusted_tester",
    )
    fw_count = models.PositiveIntegerField(default=0, help_text="Firmwares verified")
    avg_rating = models.FloatField(default=0.0)
    is_active = models.BooleanField(default=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "fw_verification_trustedtester"
        verbose_name = "Trusted Tester"
        verbose_name_plural = "Trusted Testers"

    def __str__(self) -> str:
        return f"TrustedTester({self.user})"


class VerificationReport(models.Model):
    """Full flash-test report for a firmware+device combination."""

    class TestMethod(models.TextChoices):
        FULL_PACKAGE = "full_package", "Full package"
        SINGLE_PARTITION = "single_partition", "Single partition"
        READBACK = "readback", "Read-back firmware"
        BOOT_CHECK = "boot_check", "Boot / basic function check"
        OTHER = "other", "Other method"

    class Verdict(models.TextChoices):
        PASS = "pass", "Pass — Works"
        PARTIAL = "partial", "Partial — Issues Found"
        FAIL = "fail", "Fail — Bricked / Non-functional"
        SKIP = "skip", "Skip — Could Not Test"

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        PUBLISHED = "published", "Published"
        REJECTED = "rejected", "Rejected"

    firmware = models.ForeignKey(
        OfficialFirmware,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="verification_reports",
    )
    firmware_id: uuid.UUID | None
    content_type = models.ForeignKey(
        ContentType,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="firmware_verification_reports",
    )
    content_type_id: int | None
    object_id = models.UUIDField(null=True, blank=True)
    firmware_target = GenericForeignKey(
        "content_type", "object_id", for_concrete_model=False
    )
    device = models.ForeignKey(
        "devices.Device",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="verification_reports",
    )
    tester = models.ForeignKey(
        TrustedTester,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports",
    )
    contributor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="firmware_verification_reports",
    )
    verdict = models.CharField(max_length=10, choices=Verdict.choices)
    test_details = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.SUBMITTED, db_index=True
    )
    is_featured = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_firmware_verification_reports",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "fw_verification_verificationreport"
        verbose_name = "Verification Report"
        verbose_name_plural = "Verification Reports"
        ordering: ClassVar[list[str]] = ["-created_at"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["content_type", "object_id", "status"],
                name="fw_verify_target_status_idx",
            ),
        ]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=(
                    Q(content_type__isnull=True, object_id__isnull=True)
                    | Q(content_type__isnull=False, object_id__isnull=False)
                ),
                name="fw_verify_target_pair",
            ),
            models.UniqueConstraint(
                fields=["contributor", "content_type", "object_id"],
                condition=Q(
                    status="submitted",
                    contributor__isnull=False,
                    content_type__isnull=False,
                    object_id__isnull=False,
                ),
                name="fw_verify_one_open_target",
            ),
        ]

    def __str__(self) -> str:
        target_id = self.object_id or self.firmware_id
        return f"Report#{self.pk} {self.verdict} for FW#{target_id or 'unknown'}"

    @property
    def test_method_label(self) -> str:
        method = (self.test_details or {}).get("method", "")
        return str(
            dict(self.TestMethod.choices).get(method, "Test method not specified")
        )


class TestResult(models.Model):
    """Individual sub-test result within a verification report."""

    class Result(models.TextChoices):
        PASS = "pass", "Pass"
        FAIL = "fail", "Fail"
        SKIP = "skip", "Skip"

    report = models.ForeignKey(
        VerificationReport, on_delete=models.CASCADE, related_name="test_results"
    )
    test_name = models.CharField(max_length=100)
    result = models.CharField(max_length=6, choices=Result.choices)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "fw_verification_testresult"
        verbose_name = "Test Result"
        verbose_name_plural = "Test Results"

    def __str__(self) -> str:
        return f"{self.test_name}: {self.result}"


class VerificationCredit(models.Model):
    """XP/credit awarded to a user for verification contribution."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="verification_credits",
    )
    firmware = models.ForeignKey(
        OfficialFirmware,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="verification_credits",
    )
    firmware_id: uuid.UUID | None
    content_type = models.ForeignKey(
        ContentType,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="firmware_verification_credits",
    )
    object_id = models.UUIDField(null=True, blank=True)
    firmware_target = GenericForeignKey(
        "content_type", "object_id", for_concrete_model=False
    )
    report = models.ForeignKey(
        VerificationReport,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="credits",
    )
    credits_earned = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "fw_verification_verificationcredit"
        verbose_name = "Verification Credit"
        verbose_name_plural = "Verification Credits"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=(
                    Q(content_type__isnull=True, object_id__isnull=True)
                    | Q(content_type__isnull=False, object_id__isnull=False)
                ),
                name="fw_credit_target_pair",
            ),
            models.UniqueConstraint(
                fields=["user", "content_type", "object_id"],
                condition=Q(
                    content_type__isnull=False,
                    object_id__isnull=False,
                ),
                name="fw_credit_user_target_once",
            ),
        ]

    def __str__(self) -> str:
        target_id = self.object_id or self.firmware_id
        return f"{self.user} +{self.credits_earned} for FW#{target_id or 'unknown'}"


# =============================================================================
# Download links
# =============================================================================


def gen_token() -> str:
    import secrets

    return secrets.token_urlsafe(32)


class DownloadTokenQuerySet(models.QuerySet):
    def for_firmware(self, firmware):
        return self.filter(**ref_kwargs(firmware))


class DownloadTokenManager(models.Manager["DownloadToken"]):
    """Default token manager exposing :class:`DownloadTokenQuerySet` filters."""

    def get_queryset(self) -> DownloadTokenQuerySet:
        return DownloadTokenQuerySet(self.model, using=self._db)

    def for_firmware(self, firmware) -> DownloadTokenQuerySet:
        """Tokens issued for ``firmware``."""
        return self.get_queryset().for_firmware(firmware)


class DownloadToken(models.Model):
    """Single-use signed token that grants access to one firmware download."""

    if TYPE_CHECKING:
        ad_logs: RelatedManager[AdGateLog]
        sessions: RelatedManager[DownloadSession]

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        USED = "used", "Used"
        EXPIRED = "expired", "Expired"
        REVOKED = "revoked", "Revoked"

    content_type = models.ForeignKey(
        ContentType, on_delete=models.CASCADE, related_name="+"
    )
    content_type_id: int
    object_id = models.UUIDField()
    firmware = GenericForeignKey("content_type", "object_id")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="download_tokens",
    )
    user_id: int | None
    token = models.CharField(
        max_length=64, unique=True, default=gen_token, db_index=True
    )
    ad_gate_required = models.BooleanField(default=True)
    ad_gate_completed = models.BooleanField(default=False)
    ip = models.GenericIPAddressField(null=True, blank=True)
    anon_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        help_text=(
            "Keyed hash of the signed download cookie that owns an anonymous token "
            "(empty for signed-in users). The IP never identifies a token."
        ),
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)
    countdown_paused_at = models.DateTimeField(null=True, blank=True)
    countdown_paused_milliseconds = models.PositiveBigIntegerField(default=0)
    countdown_heartbeat_at = models.DateTimeField(null=True, blank=True)

    objects = DownloadTokenManager()

    class Meta:
        db_table = "download_links_downloadtoken"
        verbose_name = "Download Token"
        verbose_name_plural = "Download Tokens"
        ordering: ClassVar[list[str]] = ["-created_at"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["token", "status"], name="dl_token_status_idx"),
            models.Index(
                fields=["content_type", "object_id", "status"],
                name="dl_token_firmware_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"Token {self.token[:10]}… [{self.status}]"


class DownloadSession(models.Model):
    """One admitted download: its state and the lease that holds a transfer slot.

    The package's "concurrent downloads" cap counts *leases*, not statuses: a session
    holds a slot from admission (token consumed) until the transfer is reported
    finished (:func:`apps.firmwares.download_leases.report_transfer`) or its lease
    runs out, whichever is first. ``lease_expires_at`` is the hard bound (link TTL
    before the file is opened, a size-aware transfer window afterwards), so a lost
    completion signal can never hold a slot for good. ``released_at`` is set when the
    slot is given back.
    """

    class Status(models.TextChoices):
        STARTED = "started", "Started"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        ABORTED = "aborted", "Aborted"

    token = models.ForeignKey(
        DownloadToken, on_delete=models.CASCADE, related_name="sessions"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="download_sessions",
    )
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True, default="")
    bytes_delivered = models.BigIntegerField(
        default=0, help_text="Bytes reported delivered (0 until a transfer reports)"
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.STARTED
    )
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    redeem_count = models.PositiveSmallIntegerField(
        default=0, help_text="How often the signed link was opened (resume budget)"
    )
    redeemed_at = models.DateTimeField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="The transfer slot is free after this moment, whatever happens",
    )
    released_at = models.DateTimeField(
        null=True, blank=True, help_text="When the transfer slot was given back"
    )

    class Meta:
        db_table = "download_links_downloadsession"
        verbose_name = "Download Session"
        verbose_name_plural = "Download Sessions"
        ordering: ClassVar[list[str]] = ["-started_at"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["user", "released_at", "lease_expires_at"],
                name="dl_session_lease_idx",
            )
        ]

    def __str__(self) -> str:
        return f"Session #{self.pk} [{self.status}]"


class AdGateLog(models.Model):
    """Records ad-gate completion for a download token.

    ``proof`` states how strong the evidence is: ``dwell`` is only the server's own
    timer (a delay and an attention signal, never a proof of an impression), while
    ``ad_unlock`` means the shop's rewarded-ad unlock of this very file, proven by the
    ads app's server-validated watch, already covered the step.
    """

    class Proof(models.TextChoices):
        DWELL = "dwell", "Server timer (delay only)"
        AD_UNLOCK = "ad_unlock", "Rewarded-ad unlock (server verified)"

    token = models.ForeignKey(
        DownloadToken, on_delete=models.CASCADE, related_name="ad_logs"
    )
    token_id: int
    session = models.ForeignKey(
        DownloadSession,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ad_logs",
    )
    ad_type = models.CharField(
        max_length=20,
        choices=[
            ("video", "Video"),
            ("banner", "Banner"),
            ("interstitial", "Interstitial"),
        ],
        default="video",
    )
    ad_network = models.CharField(max_length=50, blank=True, default="")
    proof = models.CharField(
        max_length=12, choices=Proof.choices, default=Proof.DWELL, db_index=True
    )
    watched_seconds = models.PositiveSmallIntegerField(default=0)
    required_seconds = models.PositiveSmallIntegerField(default=30)
    credits_earned = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    completed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "download_links_adgatelog"
        verbose_name = "Ad Gate Log"
        verbose_name_plural = "Ad Gate Logs"
        ordering: ClassVar[list[str]] = ["-created_at"]

    def __str__(self) -> str:
        return f"AdGate {self.ad_type} token #{self.token_id}"


class HotlinkBlock(models.Model):
    """Domain-level hotlinking protection entries."""

    domain = models.CharField(max_length=253, unique=True, db_index=True)
    reason = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    blocked_count = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "download_links_hotlinkblock"
        verbose_name = "Hotlink Block"
        verbose_name_plural = "Hotlink Blocks"
        ordering: ClassVar[list[str]] = ["-blocked_count"]

    def __str__(self) -> str:
        return f"{self.domain} [{'active' if self.is_active else 'inactive'}]"


class DownloadRule(models.TextChoices):
    """The lifetime rule that decides how long a served file stays fetchable."""

    FREE = "free", "Free re-download allowance"
    PACKAGE = "package", "Package period"
    LIFETIME = "lifetime", "Lifetime (bought)"


class ServedDownload(models.Model):
    """The single record of a file served to a signed-in user (their library).

    One row per (user, firmware): serving the same file again only refreshes
    ``last_served_at`` and ``times_served`` and never charges a second time.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="served_downloads",
    )
    user_id: int
    content_type = models.ForeignKey(
        ContentType, on_delete=models.CASCADE, related_name="+"
    )
    content_type_id: int
    object_id = models.UUIDField()
    firmware = GenericForeignKey("content_type", "object_id")
    tier = models.CharField(
        max_length=16, choices=AccessTier.choices, default=AccessTier.FREE
    )
    paid_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    charged_quota = models.BooleanField(
        default=False, help_text="Counted against the user's package quota"
    )
    access_rule = models.CharField(
        max_length=10,
        choices=DownloadRule.choices,
        default=DownloadRule.FREE,
        db_index=True,
        help_text=(
            "How long the file stays fetchable: free (bounded re-download allowance), "
            "package (while the package period it was served under is live) or "
            "lifetime (bought one by one)."
        ),
    )
    user_package_id = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text="Package period the file was served under (shop UserPackage id)",
    )
    served_at = models.DateTimeField(auto_now_add=True)
    last_served_at = models.DateTimeField(default=timezone.now)
    times_served = models.PositiveIntegerField(default=1)

    class Meta:
        ordering: ClassVar[list[str]] = ["-served_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["user", "content_type", "object_id"],
                name="served_download_user_file_unique",
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "-served_at"], name="served_user_idx"),
            models.Index(fields=["content_type", "object_id"], name="served_file_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} ← {self.content_type_id}/{self.object_id} [{self.tier}]"


# ---------------------------------------------------------------------------
# Changelog models
# ---------------------------------------------------------------------------


class ChangelogEntry(models.Model):
    """Platform-level changelog entry (public releases feed)."""

    if TYPE_CHECKING:
        release_notes: RelatedManager[ReleaseNote]

    version = models.CharField(max_length=30, unique=True)
    title = models.CharField(max_length=200)
    summary = models.TextField(blank=True, default="")
    changes = models.JSONField(
        default=list,
        blank=True,
        help_text="Structured list of change objects {type, description}",
    )
    release_date = models.DateField(db_index=True)
    is_published = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "changelog_changelogentry"
        verbose_name = "Changelog Entry"
        verbose_name_plural = "Changelog Entries"
        ordering: ClassVar[list[str]] = ["-release_date"]

    def __str__(self) -> str:
        return f"v{self.version}: {self.title}"


class ReleaseNote(models.Model):
    """Individual release note line item within a ChangelogEntry."""

    class Category(models.TextChoices):
        FEATURE = "feature", "New Feature"
        IMPROVEMENT = "improvement", "Improvement"
        BUG_FIX = "bug_fix", "Bug Fix"
        SECURITY = "security", "Security"
        BREAKING = "breaking", "Breaking Change"
        DEPRECATED = "deprecated", "Deprecation"

    entry = models.ForeignKey(
        ChangelogEntry, on_delete=models.CASCADE, related_name="release_notes"
    )
    category = models.CharField(max_length=15, choices=Category.choices)
    description = models.TextField()
    is_breaking = models.BooleanField(default=False)

    class Meta:
        db_table = "changelog_releasenote"
        verbose_name = "Release Note"
        verbose_name_plural = "Release Notes"
        ordering: ClassVar[list[str]] = ["-id"]

    def __str__(self) -> str:
        return f"[{self.category}] {self.description[:60]}"


class FirmwareDiff(models.Model):
    """Computed diff between two firmware versions."""

    old_firmware = models.ForeignKey(
        OfficialFirmware,
        on_delete=models.CASCADE,
        related_name="diffs_as_old",
    )
    old_firmware_id: uuid.UUID
    new_firmware = models.ForeignKey(
        OfficialFirmware,
        on_delete=models.CASCADE,
        related_name="diffs_as_new",
    )
    new_firmware_id: uuid.UUID
    diff_html = models.TextField(blank=True, default="")
    diff_text = models.TextField(blank=True, default="")
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "changelog_firmwarediff"
        verbose_name = "Firmware Diff"
        verbose_name_plural = "Firmware Diffs"
        unique_together: ClassVar[list[tuple[str, str]]] = [
            ("old_firmware", "new_firmware")
        ]

    def __str__(self) -> str:
        return f"Diff FW#{self.old_firmware_id} → FW#{self.new_firmware_id}"


# ══════════════════════════════════════════════════════════════════════════════
# Flashing Tools & Guides
# ══════════════════════════════════════════════════════════════════════════════


class FlashingToolCategory(Timestamped):
    """A category of flashing tools and guides.

    ``general`` categories are the hand-made legacy groups (OEM, Crack/Patched, ...)
    and the tool's own ``FlashingTool.category``. The other kinds are generated and
    kept in sync by ``apps.firmwares.tool_categories``: one per chipset vendor
    (``chipset_vendor``) with its product families as children (``chipset_family``),
    one per brand (``brand``) and one per device operating system (``os_type``).
    Which tools and guides belong to a generated category is derived from their
    chipsets, brands and OS, never stored twice.
    """

    if TYPE_CHECKING:
        children: RelatedManager[FlashingToolCategory]
        tools: RelatedManager[FlashingTool]

    class Kind(models.TextChoices):
        GENERAL = "general", "General"
        CHIPSET_VENDOR = "chipset_vendor", "Chipset vendor"
        CHIPSET_FAMILY = "chipset_family", "Chipset family"
        BRAND = "brand", "Brand"
        OS_TYPE = "os_type", "Operating system"

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True, default="")
    icon = models.CharField(max_length=50, blank=True, default="wrench")
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    kind = models.CharField(
        max_length=20, choices=Kind.choices, default=Kind.GENERAL, db_index=True
    )
    if TYPE_CHECKING:

        def get_kind_display(self) -> str: ...

    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        help_text="Chipset families sit under their vendor.",
    )
    parent_id: int | None
    vendor = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Canonical chipset vendor label (vendor and family categories).",
    )
    family = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Chipset family label (family categories).",
    )
    brand = models.ForeignKey(
        "firmwares.Brand",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tool_categories",
        help_text="The brand this category was generated for (brand categories).",
    )
    brand_id: int | None
    os_key = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Operating system key, e.g. android or ios (OS categories).",
    )
    is_auto = models.BooleanField(
        default=False,
        help_text="Generated and kept in sync automatically from the catalogue.",
    )
    slug_history = models.JSONField(
        default=list,
        blank=True,
        help_text="Earlier slugs; they redirect to the current one.",
    )

    class Meta(Timestamped.Meta):
        db_table = "firmwares_flashingtoolcategory"
        verbose_name = "Flashing Tool Category"
        verbose_name_plural = "Flashing Tool Categories"
        ordering: ClassVar[list[str]] = ["sort_order", "name"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["vendor"],
                condition=Q(kind="chipset_vendor"),
                name="tool_cat_one_per_vendor",
            ),
            models.UniqueConstraint(
                fields=["vendor", "family"],
                condition=Q(kind="chipset_family"),
                name="tool_cat_one_per_family",
            ),
            models.UniqueConstraint(
                fields=["brand"],
                condition=Q(kind="brand", brand__isnull=False),
                name="tool_cat_one_per_brand",
            ),
            models.UniqueConstraint(
                fields=["os_key"],
                condition=Q(kind="os_type"),
                name="tool_cat_one_per_os",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        from django.urls import reverse

        return reverse("firmwares:flashing_category", kwargs={"slug": self.slug})


class FlashingTool(Timestamped):
    """Catalog of flashing/unlocking/rooting tools for various devices."""

    class ToolType(models.TextChoices):
        OEM = "oem", "OEM Official"
        CRACK = "crack", "Crack / Patched"
        LOCAL_MARKET = "local_market", "Local Market"
        FREE = "free", "Free / Freeware"
        OPEN_SOURCE = "open_source", "Open Source"

    class Platform(models.TextChoices):
        WINDOWS = "windows", "Windows"
        MAC = "macos", "macOS"
        LINUX = "linux", "Linux"
        ANDROID = "android", "Android"
        MULTI = "multi", "Multi-Platform"

    class RiskLevel(models.TextChoices):
        SAFE = "safe", "Safe"
        MODERATE = "moderate", "Moderate"
        ADVANCED = "advanced", "Advanced"
        RISKY = "risky", "Risky"

    category = models.ForeignKey(
        FlashingToolCategory,
        on_delete=models.PROTECT,
        related_name="tools",
        help_text="Deleting a category never deletes its tools: move them first.",
    )
    category_id: int
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    description = models.TextField(blank=True, default="")
    tool_type = models.CharField(
        max_length=20, choices=ToolType.choices, default=ToolType.FREE
    )
    if TYPE_CHECKING:

        def get_tool_type_display(self) -> str: ...

    platform = models.CharField(
        max_length=20, choices=Platform.choices, default=Platform.WINDOWS
    )
    if TYPE_CHECKING:

        def get_platform_display(self) -> str: ...

    risk_level = models.CharField(
        max_length=20, choices=RiskLevel.choices, default=RiskLevel.SAFE
    )
    if TYPE_CHECKING:

        def get_risk_level_display(self) -> str: ...

    supported_brands = models.ManyToManyField(
        Brand, blank=True, related_name="flashing_tools"
    )
    chipsets = models.ManyToManyField(
        Chipset,
        blank=True,
        related_name="flashing_tools",
        help_text="Chipsets this tool can flash",
    )
    download_url = models.URLField(max_length=500, blank=True, default="")
    official_url = models.URLField(max_length=500, blank=True, default="")
    version = models.CharField(max_length=50, blank=True, default="")
    last_version_date = models.DateField(null=True, blank=True)
    is_free = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    hero_image = models.ImageField(
        upload_to="flashing_tools/",
        blank=True,
        null=True,
        validators=[validate_catalog_image_size],
        help_text="Tool image (2 MiB maximum).",
    )
    instructions = models.TextField(
        blank=True,
        default="",
        help_text="Usage instructions, formatted with the editor",
    )
    features = models.JSONField(
        default=list, blank=True, help_text="Feature bullet points"
    )
    requirements = models.JSONField(
        default=list, blank=True, help_text="System requirements"
    )
    is_active = models.BooleanField(default=True)
    views_count = models.PositiveIntegerField(default=0)
    downloads_count = models.PositiveIntegerField(default=0)

    class Meta(Timestamped.Meta):
        db_table = "firmwares_flashingtool"
        verbose_name = "Flashing Tool"
        verbose_name_plural = "Flashing Tools"
        ordering: ClassVar[list[str]] = ["-is_featured", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_tool_type_display()})"


class DeviceDriver(Timestamped):
    """Curated source metadata for OEM and service-tool device drivers."""

    class SourceType(models.TextChoices):
        OEM = "oem", "OEM"
        SERVICE_TOOL = "service_tool", "Service-tool source"

    class Platform(models.TextChoices):
        WINDOWS = "windows", "Windows"
        MACOS = "macos", "macOS"
        LINUX = "linux", "Linux"
        MULTI = "multi", "Multi-platform"

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    provider_name = models.CharField(
        max_length=150,
        help_text=(
            "Manufacturer or service-tool name shown only in the driver catalog. "
            "Service-tool examples include CM2, UnlockTool, Furious Gold, UMT, "
            "Easy Box, Octoplus, Z3X and Pandora; list only verified driver sources."
        ),
    )
    source_type = models.CharField(
        max_length=20,
        choices=SourceType.choices,
        default=SourceType.OEM,
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="driver_sources",
    )
    brand_id: int | None
    chipset = models.ForeignKey(
        Chipset,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="driver_sources",
    )
    chipset_id: int | None
    platform = models.CharField(
        max_length=20,
        choices=Platform.choices,
        default=Platform.WINDOWS,
    )
    version = models.CharField(max_length=80, blank=True, default="")
    description = models.TextField(blank=True, default="")
    source_url = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="Publisher source page only. Direct binaries are not hosted.",
    )
    last_verified_on = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(
        default=False,
        help_text="Only reviewed driver metadata is shown publicly.",
    )

    class Meta(Timestamped.Meta):
        ordering: ClassVar[list[str]] = ["provider_name", "name"]
        verbose_name = "Device driver source"
        verbose_name_plural = "Device driver sources"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(brand__isnull=False) | Q(chipset__isnull=False),
                name="driver_has_scope_ck",
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["is_active", "source_type"],
                name="driver_active_type_idx",
            )
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if not self.brand_id and not self.chipset_id:
            errors["brand"] = "Select a brand, a chipset, or both."
        if self.source_url and not self.source_url.lower().startswith("https://"):
            errors["source_url"] = "Driver source links must use HTTPS."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.name} ({self.provider_name})"

    def get_absolute_url(self) -> str:
        from django.urls import reverse

        return reverse("firmwares:driver_detail", kwargs={"slug": self.slug})


class FlashingGuideTemplate(Timestamped):
    """
    Templates for auto-generating blog posts about flashing guides.
    Can be per-brand, per-chipset, or per-category (e.g. 'How to flash Samsung').
    """

    class GuideType(models.TextChoices):
        STOCK_FLASH = "stock_flash", "Stock Firmware Flash"
        CUSTOM_ROM = "custom_rom", "Custom ROM Installation"
        UNLOCK_BOOTLOADER = "unlock_bootloader", "Bootloader Unlock"
        ROOT = "root", "Root Access"
        RECOVERY = "recovery", "Recovery Installation"
        FRP_BYPASS = "frp_bypass", "FRP Bypass"
        DOWNGRADE = "downgrade", "Firmware Downgrade"
        REPAIR = "repair", "Brick Repair"
        GENERAL = "general", "General Guide"

    title_template = models.CharField(
        max_length=300,
        help_text="Use {brand}, {model}, {chipset}, {guide_type} placeholders",
    )
    body_template = models.TextField(
        help_text=(
            "Markdown. Use {brand}, {model}, {chipset}, {tools}, {drivers}, {steps} "
            "placeholders"
        )
    )
    summary_template = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text="SEO summary template with same placeholders",
    )
    guide_type = models.CharField(
        max_length=30, choices=GuideType.choices, default=GuideType.STOCK_FLASH
    )
    if TYPE_CHECKING:

        def get_guide_type_display(self) -> str: ...

    brand = models.ForeignKey(
        Brand,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="guide_templates",
        help_text="Generate guides for this brand. Leave empty for generic.",
    )
    brand_id: int | None
    chipset_filter = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Only generate for models with this chipset (partial match)",
    )
    recommended_tools = models.ManyToManyField(
        FlashingTool,
        blank=True,
        related_name="guide_templates",
    )
    auto_generate = models.BooleanField(
        default=False,
        help_text="Automatically generate blog posts for matching brand/models",
    )
    submit_for_review = models.BooleanField(
        default=False,
        help_text="Automatically submit generated guides for editorial review; never publish directly.",
    )
    is_active = models.BooleanField(default=True)
    generated_count = models.PositiveIntegerField(
        default=0, help_text="Number of posts generated from this template"
    )

    class Meta(Timestamped.Meta):
        db_table = "firmwares_flashingguidetemplate"
        verbose_name = "Flashing Guide Template"
        verbose_name_plural = "Flashing Guide Templates"
        ordering: ClassVar[list[str]] = ["guide_type", "brand__name"]

    def __str__(self) -> str:
        brand_str = self.brand.name if self.brand else "Generic"
        return f"{self.get_guide_type_display()} — {brand_str}"


class GeneratedFlashingGuide(Timestamped):
    """Track which blog posts were auto-generated from guide templates."""

    driver_sources: list[DeviceDriver]
    related_tools: list[FlashingTool]
    related_chipsets: list[Chipset]
    related_chipset_vendors: list[ChipsetVendor]
    related_models: list[Model]
    related_variants: list[Variant]

    template = models.ForeignKey(
        FlashingGuideTemplate,
        on_delete=models.CASCADE,
        related_name="generated_guides",
    )
    post = models.OneToOneField(
        "blog.Post",
        on_delete=models.CASCADE,
        related_name="flashing_guide_source",
    )
    post_id: int
    brand = models.ForeignKey(
        Brand,
        on_delete=models.CASCADE,
        related_name="generated_guides",
    )
    model = models.ForeignKey(
        "firmwares.Model",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="generated_guides",
    )
    model_id: int | None
    chipset = models.CharField(max_length=100, blank=True, default="")

    class Meta(Timestamped.Meta):
        db_table = "firmwares_generatedflashingguide"
        verbose_name = "Generated Flashing Guide"
        verbose_name_plural = "Generated Flashing Guides"
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["template", "brand", "model"],
                condition=Q(model__isnull=False),
                name="generated_guide_unique_model",
            ),
            models.UniqueConstraint(
                fields=["template", "brand"],
                condition=Q(model__isnull=True),
                name="generated_guide_unique_brand",
            ),
        ]

    def __str__(self) -> str:
        model_str = self.model.name if self.model else "All"
        return f"Guide: {self.brand.name} {model_str}"


class CatalogUpdateProposal(Timestamped):
    """Member-proposed descriptive corrections to existing firmware catalog data."""

    class TargetKind(models.TextChoices):
        BRAND = "brand", "Brand"
        CHIPSET_VENDOR = "chipset_vendor", "Chipset vendor"
        CHIPSET = "chipset", "Chipset"
        MODEL = "model", "Device model"
        FLASHING_TOOL = "flashing_tool", "Flashing tool"
        GUIDE_TEMPLATE = "guide_template", "Flashing guide template"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        STALE = "stale", "Stale"

    target_kind = models.CharField(max_length=24, choices=TargetKind.choices)
    if TYPE_CHECKING:

        def get_target_kind_display(self) -> str: ...

    brand = models.ForeignKey(
        Brand,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="update_proposals",
    )
    brand_id: int | None
    chipset_vendor = models.ForeignKey(
        ChipsetVendor,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="update_proposals",
    )
    chipset = models.ForeignKey(
        Chipset,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="update_proposals",
    )
    model = models.ForeignKey(
        Model,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="update_proposals",
    )
    flashing_tool = models.ForeignKey(
        FlashingTool,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="update_proposals",
    )
    guide_template = models.ForeignKey(
        FlashingGuideTemplate,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="update_proposals",
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="firmware_catalog_update_proposals",
    )
    submitted_by_id: int
    base_values = models.JSONField()
    proposed_values = models.JSONField()
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_firmware_catalog_update_proposals",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_reason = models.CharField(max_length=1000, blank=True, default="")

    class Meta(Timestamped.Meta):
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=(
                    Q(
                        target_kind="brand",
                        brand__isnull=False,
                        chipset_vendor__isnull=True,
                        chipset__isnull=True,
                        model__isnull=True,
                        flashing_tool__isnull=True,
                        guide_template__isnull=True,
                    )
                    | Q(
                        target_kind="chipset_vendor",
                        brand__isnull=True,
                        chipset_vendor__isnull=False,
                        chipset__isnull=True,
                        model__isnull=True,
                        flashing_tool__isnull=True,
                        guide_template__isnull=True,
                    )
                    | Q(
                        target_kind="chipset",
                        brand__isnull=True,
                        chipset_vendor__isnull=True,
                        chipset__isnull=False,
                        model__isnull=True,
                        flashing_tool__isnull=True,
                        guide_template__isnull=True,
                    )
                    | Q(
                        target_kind="model",
                        brand__isnull=True,
                        chipset_vendor__isnull=True,
                        chipset__isnull=True,
                        model__isnull=False,
                        flashing_tool__isnull=True,
                        guide_template__isnull=True,
                    )
                    | Q(
                        target_kind="flashing_tool",
                        brand__isnull=True,
                        chipset_vendor__isnull=True,
                        chipset__isnull=True,
                        model__isnull=True,
                        flashing_tool__isnull=False,
                        guide_template__isnull=True,
                    )
                    | Q(
                        target_kind="guide_template",
                        brand__isnull=True,
                        chipset_vendor__isnull=True,
                        chipset__isnull=True,
                        model__isnull=True,
                        flashing_tool__isnull=True,
                        guide_template__isnull=False,
                    )
                ),
                name="fw_update_proposal_one_target",
            ),
            models.UniqueConstraint(
                fields=["brand", "submitted_by"],
                condition=Q(target_kind="brand", status="pending", brand__isnull=False),
                name="fw_brand_proposal_pending_once",
            ),
            models.UniqueConstraint(
                fields=["chipset_vendor", "submitted_by"],
                condition=Q(
                    target_kind="chipset_vendor",
                    status="pending",
                    chipset_vendor__isnull=False,
                ),
                name="fw_vendor_proposal_pending_once",
            ),
            models.UniqueConstraint(
                fields=["chipset", "submitted_by"],
                condition=Q(
                    target_kind="chipset", status="pending", chipset__isnull=False
                ),
                name="fw_chipset_proposal_pending_once",
            ),
            models.UniqueConstraint(
                fields=["model", "submitted_by"],
                condition=Q(target_kind="model", status="pending", model__isnull=False),
                name="fw_model_proposal_pending_once",
            ),
            models.UniqueConstraint(
                fields=["flashing_tool", "submitted_by"],
                condition=Q(
                    target_kind="flashing_tool",
                    status="pending",
                    flashing_tool__isnull=False,
                ),
                name="fw_tool_proposal_pending_once",
            ),
            models.UniqueConstraint(
                fields=["guide_template", "submitted_by"],
                condition=Q(
                    target_kind="guide_template",
                    status="pending",
                    guide_template__isnull=False,
                ),
                name="fw_guide_proposal_pending_once",
            ),
        ]


class AutomatedBlogLink(Timestamped):
    """Maps a brand, model or chipset to its single automated blog post."""

    class Kind(models.TextChoices):
        BRAND = "brand", "Brand"
        MODEL = "model", "Model"
        CHIPSET = "chipset", "Chipset"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    brand = models.ForeignKey(
        Brand,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="blog_links",
    )
    model = models.ForeignKey(
        Model,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="blog_links",
    )
    model_id: int | None
    chipset = models.ForeignKey(
        Chipset,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="blog_links",
    )
    post = models.OneToOneField(
        "blog.Post",
        on_delete=models.CASCADE,
        related_name="firmware_automation_link",
    )
    post_id: int
    content_hash = models.CharField(max_length=64, blank=True, default="")
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta(Timestamped.Meta):
        verbose_name = "Automated Blog Link"
        verbose_name_plural = "Automated Blog Links"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["brand"], condition=Q(kind="brand"), name="auto_blog_one_brand"
            ),
            models.UniqueConstraint(
                fields=["model"], condition=Q(kind="model"), name="auto_blog_one_model"
            ),
            models.UniqueConstraint(
                fields=["chipset"],
                condition=Q(kind="chipset"),
                name="auto_blog_one_chipset",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        kind="brand",
                        brand__isnull=False,
                        model__isnull=True,
                        chipset__isnull=True,
                    )
                    | Q(
                        kind="model",
                        model__isnull=False,
                        brand__isnull=True,
                        chipset__isnull=True,
                    )
                    | Q(
                        kind="chipset",
                        chipset__isnull=False,
                        brand__isnull=True,
                        model__isnull=True,
                    )
                ),
                name="auto_blog_target_matches_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} blog link → post #{self.post_id}"
