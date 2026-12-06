"""Firmware upload, external submission, moderation and routing services.

Moderation is app-owned: staff holding ``firmwares.change_pendingfirmware`` approve
or reject a ``PendingFirmware``. Approval routes it to the typed firmware table
(``is_verified=True`` makes it public) and records reviewer, timestamp and notes.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone

from apps.core.editor.sanitizer import sanitize_stored_html, text_length

from . import conf
from .access import is_seller
from .catalog_requests import fulfil_matching_requests
from .constants import MAIN_CATEGORIES, MAX_PRICE
from .crypto import encrypt_password
from .events import announce_approval
from .models import (
    AccessTier,
    BaseFirmware,
    Brand,
    EngineeringFirmware,
    FirmwarePackageFormat,
    FirmwareSourceType,
    Model,
    ModifiedFirmware,
    OfficialFirmware,
    OtherFirmware,
    PendingFirmware,
    ReadbackFirmware,
    TrustedTester,
    UnclassifiedFirmware,
    Variant,
    VerificationCredit,
    VerificationReport,
    is_verified_file_size,
)
from .notifications import notify_users
from .package_formats import device_format_error
from .sources import validate_external_url

logger = logging.getLogger(__name__)

DEFAULT_ALLOWED_EXTENSIONS = (
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".tar.xz",
    ".tar.md5",
    ".gz",
    ".xz",
    ".bin",
    ".img",
    ".mbn",
    ".pac",
    ".ofp",
    ".ops",
    ".nb0",
    ".lz4",
    ".scatter",
    ".md5",
    ".ipsw",
    ".app",
)
ALLOWED_CONTENT_TYPES = {
    "",
    "text/plain",
    "application/octet-stream",
    "application/zip",
    "application/x-zip-compressed",
    "application/x-7z-compressed",
    "application/vnd.rar",
    "application/x-rar-compressed",
    "application/x-tar",
    "application/gzip",
    "application/x-gzip",
    "application/x-xz",
    "application/x-compressed",
    "application/x-compressed-tar",
    "binary/octet-stream",
}
CATEGORY_KEYS = {key for key, _label in MAIN_CATEGORIES}
FIRMWARE_MODELS: dict[str, type[BaseFirmware]] = {
    "official": OfficialFirmware,
    "engineering": EngineeringFirmware,
    "readback": ReadbackFirmware,
    "modified": ModifiedFirmware,
    "other": OtherFirmware,
    "unclassified": UnclassifiedFirmware,
}
SUBTYPE_CATEGORIES = {"engineering", "modified", "other"}
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
CHUNK_SIZE = 1024 * 1024
MAX_NOTES_LENGTH = 2000
MAX_ARCHIVE_PASSWORD_LENGTH = 256
REVIEW_PERMISSION = "firmwares.change_pendingfirmware"


class FirmwareUploadError(ValueError):
    """Raised when an upload or external submission is rejected."""


class SubmissionRateLimited(FirmwareUploadError):
    """Raised when a user submitted too many files in the last hour."""


RELEASE_INFO_LIMITS = {"build_number": 128, "android_version": 32, "changelog": 5000}


def uploads_per_hour() -> int:
    return int(getattr(settings, "FIRMWARE_UPLOADS_PER_HOUR", 10))


def check_submission_rate(user) -> None:
    """Reject a submission when ``user`` already sent the hourly maximum."""
    recent = PendingFirmware.objects.filter(
        uploader=user, created_at__gte=timezone.now() - timedelta(hours=1)
    ).count()
    if recent >= uploads_per_hour():
        raise SubmissionRateLimited(
            f"You can submit at most {uploads_per_hour()} files per hour. "
            "Please try again later."
        )


def resolve_submission_tier(
    uploader, access_tier: str | None, proposed_price: Any
) -> tuple[str, Decimal | None]:
    """Validate the tier and proposed price an uploader may ask for.

    Everyone's files are free or featured. Only approved marketplace sellers may offer
    paid files (with a proposed price), and nobody sets the approved price at
    submission time.
    """
    tier = access_tier or AccessTier.FREE
    if tier not in AccessTier.values:
        raise FirmwareUploadError("Unsupported access tier.")
    has_price = proposed_price not in (None, "")
    if tier == AccessTier.FREE:
        if has_price:
            raise FirmwareUploadError("Free files cannot have a price.")
        return AccessTier.FREE, None
    if tier == AccessTier.FEATURED:
        if has_price:
            raise FirmwareUploadError("Featured files do not take a price.")
        return AccessTier.FEATURED, None
    if not is_seller(uploader):
        raise FirmwareUploadError(
            "Only approved marketplace sellers can offer paid files."
        )
    try:
        price = Decimal(str(proposed_price)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as error:
        raise FirmwareUploadError("Enter the proposed price as a number.") from error
    if not has_price or price <= 0 or price > MAX_PRICE:
        raise FirmwareUploadError(
            "A proposed price greater than zero is required for paid files."
        )
    return AccessTier.PAID, price


def submission_metadata(
    extra_info: str | None, release_info: dict[str, str] | None
) -> dict[str, str]:
    """Reviewer-facing details stored with a pending submission."""
    metadata: dict[str, str] = {}
    for key, value in (release_info or {}).items():
        text = (value or "").strip()
        if key == "changelog":
            text = sanitize_stored_html(text)
        if not text:
            continue
        size = text_length(text) if key == "changelog" else len(text)
        if size > RELEASE_INFO_LIMITS.get(key, MAX_NOTES_LENGTH):
            raise FirmwareUploadError(
                f"{key.replace('_', ' ').capitalize()} is too long."
            )
        metadata[key] = text
    if extra_info:
        metadata["extra_info"] = extra_info
    return metadata


def storage_root() -> Path:
    configured = getattr(settings, "FIRMWARE_STORAGE_ROOT", None)
    return Path(configured) if configured is not None else conf.base_dir() / "storage"


def max_upload_bytes() -> int:
    return int(getattr(settings, "FIRMWARE_MAX_UPLOAD_BYTES", 100 * 1024 * 1024))


def allowed_extensions() -> tuple[str, ...]:
    configured = getattr(
        settings, "FIRMWARE_ALLOWED_EXTENSIONS", DEFAULT_ALLOWED_EXTENSIONS
    )
    return tuple(str(item).lower() for item in configured)


def calc_storage_path(brand_slug, model_slug, variant_slug, category, fw_id):
    return (
        storage_root() / brand_slug / model_slug / variant_slug / category / str(fw_id)
    )


def _safe_filename(name: str) -> str:
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = re.sub(r"[\x00-\x1f]", "", base).strip()[:255]
    if not base or base.startswith("."):
        raise FirmwareUploadError("A valid file name is required.")
    return base


def _validate_file_name(name: str) -> None:
    lowered = name.lower()
    if not lowered.endswith(allowed_extensions()):
        raise FirmwareUploadError("This file type is not accepted for firmware upload.")


def _is_within(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def _require_device_format(package_format: str, brand, model, variant) -> None:
    """Reject a package format that does not fit the device's chipset vendor."""
    message = device_format_error(
        package_format, variant=variant, model=model, brand=brand
    )
    if message:
        raise ValueError(message)


def handle_upload(
    *,
    uploader,
    uploaded_brand,
    uploaded_model,
    uploaded_variant,
    file_obj,
    is_password_protected,
    password,
    extra_info=None,
    package_format: str = FirmwarePackageFormat.UNKNOWN,
    access_tier: str = AccessTier.FREE,
    proposed_price: Any = None,
    release_info: dict[str, str] | None = None,
):
    """Stage an uploaded file, hash it, and create its pending record."""
    if password is not None and (
        not isinstance(password, str) or len(password) > MAX_ARCHIVE_PASSWORD_LENGTH
    ):
        raise FirmwareUploadError("Archive passwords must be 256 characters or fewer.")
    if package_format not in FirmwarePackageFormat.values:
        raise ValueError("Unsupported firmware package format.")
    _require_device_format(
        package_format, uploaded_brand, uploaded_model, uploaded_variant
    )
    tier, price = resolve_submission_tier(uploader, access_tier, proposed_price)
    metadata = submission_metadata(extra_info, release_info)

    safe_name = _safe_filename(file_obj.name)
    _validate_file_name(safe_name)
    content_type = (getattr(file_obj, "content_type", "") or "").split(";")[0].lower()
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise FirmwareUploadError("This content type is not accepted for firmware.")
    limit = max_upload_bytes()
    declared = getattr(file_obj, "size", None)
    if declared is not None and declared > limit:
        raise FirmwareUploadError(
            f"Upload exceeds maximum allowed size of {limit} bytes"
        )

    tmp_dir = storage_root() / "pending" / str(uuid.uuid4())
    tmp_dir.mkdir(parents=True, exist_ok=True)
    file_path = tmp_dir / safe_name
    digest = hashlib.sha256()
    written = 0
    try:
        with open(file_path, "wb") as handle:
            for chunk in file_obj.chunks(CHUNK_SIZE):
                written += len(chunk)
                if written > limit:
                    raise FirmwareUploadError(
                        f"Upload exceeds maximum allowed size of {limit} bytes"
                    )
                digest.update(chunk)
                handle.write(chunk)
        if not written:
            raise FirmwareUploadError("The uploaded file is empty.")
        password_token = (
            encrypt_password(password) if (is_password_protected and password) else ""
        )
        return PendingFirmware.objects.create(
            original_file_name=safe_name,
            source_type=FirmwareSourceType.STORED,
            stored_file_path=str(file_path),
            file_size=written,
            file_hash=digest.hexdigest(),
            uploader=uploader,
            uploaded_brand=uploaded_brand,
            uploaded_model=uploaded_model,
            uploaded_variant=uploaded_variant,
            package_format=package_format,
            is_password_protected=is_password_protected,
            encrypted_password=password_token,
            metadata=metadata,
            access_tier=tier,
            proposed_price=price,
        )
    except (FirmwareUploadError, DatabaseError, OSError):
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def submit_external_firmware(
    *,
    uploader,
    url: str,
    original_file_name: str,
    uploaded_brand=None,
    uploaded_model=None,
    uploaded_variant=None,
    package_format: str = FirmwarePackageFormat.UNKNOWN,
    extra_info: str | None = None,
    file_size: int,
    file_hash: str = "",
    access_tier: str = AccessTier.FREE,
    proposed_price: Any = None,
    release_info: dict[str, str] | None = None,
):
    """Create a pending record for a file hosted on an allowlisted external host.

    Idempotent: resubmitting a URL that is still pending returns the same record.
    """
    if package_format not in FirmwarePackageFormat.values:
        raise ValueError("Unsupported firmware package format.")
    _require_device_format(
        package_format, uploaded_brand, uploaded_model, uploaded_variant
    )
    tier, price = resolve_submission_tier(uploader, access_tier, proposed_price)
    metadata = submission_metadata(extra_info, release_info)
    safe_name = _safe_filename(original_file_name)
    _validate_file_name(safe_name)
    clean_url = validate_external_url(url)
    clean_hash = (file_hash or "").strip().lower()
    if clean_hash and not SHA256_PATTERN.match(clean_hash):
        raise FirmwareUploadError("file_hash must be a SHA-256 hex digest.")
    if not is_verified_file_size(file_size):
        raise FirmwareUploadError(
            "Enter the verified firmware file size in bytes (greater than zero)."
        )
    with transaction.atomic():
        existing = (
            PendingFirmware.objects.select_for_update()
            .filter(
                source_type=FirmwareSourceType.EXTERNAL,
                external_url=clean_url,
                admin_decision="pending",
            )
            .first()
        )
        if existing is not None:
            if existing.file_size is None:
                existing.file_size = file_size
                existing.save(update_fields=["file_size"])
            elif existing.file_size != file_size:
                raise FirmwareUploadError(
                    "This link is already pending with a different file size."
                )
            return existing
        return PendingFirmware.objects.create(
            original_file_name=safe_name,
            source_type=FirmwareSourceType.EXTERNAL,
            external_url=clean_url,
            file_size=file_size,
            file_hash=clean_hash,
            uploader=uploader,
            uploaded_brand=uploaded_brand,
            uploaded_model=uploaded_model,
            uploaded_variant=uploaded_variant,
            package_format=package_format,
            metadata=metadata,
            access_tier=tier,
            proposed_price=price,
        )


def _require_reviewer(user) -> None:
    if not (
        getattr(user, "is_authenticated", False)
        and user.is_active
        and user.is_staff
        and user.has_perm(REVIEW_PERMISSION)
    ):
        raise PermissionDenied("Firmware review permission is required.")


def _clean_notes(notes: str, *, required: bool = False) -> str:
    value = (notes or "").strip()
    if required and not value:
        raise ValidationError("A reason is required for this decision.")
    if len(value) > MAX_NOTES_LENGTH:
        raise ValidationError(f"Notes must not exceed {MAX_NOTES_LENGTH} characters.")
    return value


def _validate_hierarchy(brand, model, variant):
    if variant is not None and model is None:
        model = variant.model
    if model is not None and brand is None:
        brand = model.brand
    if model is not None and brand is not None and model.brand_id != brand.pk:
        raise ValidationError("The selected model does not belong to the brand.")
    if variant is not None and model is not None and variant.model_id != model.pk:
        raise ValidationError("The selected variant does not belong to the model.")
    return brand, model, variant


TIER_RANK: dict[str, int] = {
    AccessTier.FREE: 0,
    AccessTier.FEATURED: 1,
    AccessTier.PAID: 2,
}


def _approval_message(
    pending: PendingFirmware, requested: str, final: str, reason: str
) -> str:
    """The approval notice; it names the access type and the reviewer's reason when
    the reviewer lowered what the contributor asked for."""
    message = f'Your firmware upload "{pending.original_file_name}" has been approved.'
    if TIER_RANK.get(final, 0) < TIER_RANK.get(requested, 0):
        message += (
            f" The access type was changed from {AccessTier(requested).label} to "
            f"{AccessTier(final).label}: {reason}"
        )
    return message


def _notify(pf: PendingFirmware, *, title: str, message: str, priority: str) -> None:
    if pf.uploader_id is None:
        return
    notify_users(
        [pf.uploader_id],
        sender=PendingFirmware,
        title=title,
        message=message,
        priority=priority,
        subject=pf.pk,
    )


def routed_record(pf: PendingFirmware):
    """Return the typed firmware record an approved pending upload became."""
    model_class = FIRMWARE_MODELS.get(pf.routed_category)
    if model_class is None or pf.routed_object_id is None:
        return None
    return model_class.objects.filter(pk=pf.routed_object_id).first()


def _hash_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _review_tier(
    pending: PendingFirmware, reviewer, access_tier: str | None, approved_price: Any
) -> tuple[str, Decimal | None]:
    """The reviewer's final tier and approved price for a pending upload."""
    tier = access_tier or pending.access_tier
    if tier not in AccessTier.values:
        raise ValidationError("Unsupported access tier.")
    has_price = approved_price not in (None, "")
    if tier == AccessTier.FREE:
        if has_price:
            raise ValidationError("Only paid files can have an approved price.")
        return AccessTier.FREE, None
    if pending.uploader_id is not None and pending.uploader_id == reviewer.pk:
        raise PermissionDenied("You cannot approve your own paid or featured file.")
    if tier == AccessTier.FEATURED:
        if has_price:
            raise ValidationError("Featured files do not take a price.")
        return AccessTier.FEATURED, None
    if not is_seller(pending.uploader):
        raise ValidationError(
            "Only files from approved marketplace sellers can be paid. "
            "Choose Free or Featured for this contributor."
        )
    if not has_price:
        raise ValidationError("An approved price is required for paid files.")
    try:
        price = Decimal(str(approved_price)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as error:
        raise ValidationError("Enter the approved price as a number.") from error
    if price <= 0 or price > MAX_PRICE:
        raise ValidationError("The approved price must be greater than zero.")
    return AccessTier.PAID, price


def approve_pending_firmware(
    pf: PendingFirmware,
    admin_user,
    *,
    category: str | None = None,
    subtype: str | None = None,
    brand: Brand | None = None,
    model: Model | None = None,
    variant: Variant | None = None,
    notes: str = "",
    unclassified_reason: str = "",
    package_format: str | None = None,
    chipset: str | None = None,
    build_number: str | None = None,
    android_version: str | None = None,
    security_patch: date | None = None,
    build_date: date | None = None,
    access_tier: str | None = None,
    approved_price: Any = None,
):
    """Approve a pending upload, route it to its typed table and make it public.

    Idempotent: approving an already approved upload returns its routed record.
    The reviewer must choose the category; an unspecified one is ``unclassified``.
    Build number, Android version, security patch and build date are optional
    reviewer-confirmed release details recorded on the published record (the
    uploader's build number and Android version are the defaults).
    The reviewer also decides the final access tier: ``access_tier`` defaults to
    the uploader's request and a paid file needs an ``approved_price``.
    """
    _require_reviewer(admin_user)
    clean_notes = _clean_notes(notes)
    final_category = category or "unclassified"
    if final_category not in CATEGORY_KEYS:
        raise ValidationError("Unsupported firmware category.")
    if package_format and package_format not in FirmwarePackageFormat.values:
        raise ValidationError("Unsupported firmware package format.")

    with transaction.atomic():
        locked = PendingFirmware.objects.select_for_update().get(pk=pf.pk)
        if locked.admin_decision == "approved":
            existing = routed_record(locked)
            if existing is not None:
                return existing
            raise ValidationError("This upload was approved but has no routed record.")
        if locked.admin_decision != "pending":
            raise ValidationError("This upload is no longer pending review.")
        if locked.source_type == FirmwareSourceType.EXTERNAL and (
            not isinstance(locked.file_size, int)
            or isinstance(locked.file_size, bool)
            or locked.file_size <= 0
        ):
            raise ValidationError(
                {"file_size": "A verified positive file size is required to approve."}
            )

        final_tier, final_price = _review_tier(
            locked, admin_user, access_tier, approved_price
        )
        requested_tier = locked.access_tier
        downgraded = TIER_RANK.get(final_tier, 0) < TIER_RANK.get(requested_tier, 0)
        if downgraded and not clean_notes:
            raise ValidationError(
                "Give the contributor a reason for lowering the access type "
                f"from {AccessTier(requested_tier).label} to "
                f"{AccessTier(final_tier).label}."
            )
        target_brand, target_model, target_variant = _validate_hierarchy(
            brand or locked.uploaded_brand,
            model or locked.uploaded_model,
            variant or locked.uploaded_variant,
        )
        format_message = device_format_error(
            package_format or locked.package_format,
            variant=target_variant,
            model=target_model,
            brand=target_brand,
            chipset_text=chipset if chipset is not None else locked.chipset,
        )
        if format_message:
            raise ValidationError(format_message)
        now = timezone.now()
        price_reviewed = final_tier != AccessTier.FREE
        base_kwargs: dict[str, Any] = {
            "original_file_name": locked.original_file_name,
            "source_type": locked.source_type,
            "stored_file_path": "",
            "external_url": locked.external_url,
            "uploader": locked.uploader,
            "brand": target_brand,
            "model": target_model,
            "variant": target_variant,
            "package_format": package_format or locked.package_format,
            "chipset": chipset if chipset is not None else locked.chipset,
            "partitions": locked.partitions,
            "is_password_protected": locked.is_password_protected,
            "encrypted_password": locked.encrypted_password,
            "metadata": locked.metadata,
            "file_size": locked.file_size,
            "file_hash": locked.file_hash,
            "is_verified": True,
            "reviewed_by": admin_user,
            "reviewed_at": now,
            "access_tier": final_tier,
            "proposed_price": locked.proposed_price,
            "approved_price": final_price,
            "price_reviewed_by": admin_user if price_reviewed else None,
            "price_reviewed_at": now if price_reviewed else None,
        }
        uploaded_info = locked.metadata or {}
        release_details = {
            "build_number": (
                build_number
                if build_number is not None
                else uploaded_info.get("build_number")
            ),
            "android_version": (
                android_version
                if android_version is not None
                else uploaded_info.get("android_version")
            ),
            "security_patch": security_patch,
            "build_date": build_date,
        }
        base_kwargs.update(
            {key: value for key, value in release_details.items() if value is not None}
        )

        source_path = Path(locked.stored_file_path) if locked.stored_file_path else None
        final_path: Path | None = None
        moved_here = False
        if locked.source_type == FirmwareSourceType.STORED:
            target_dir = calc_storage_path(
                target_brand.slug if target_brand else "unknown",
                target_model.slug if target_model else "unknown",
                target_variant.slug if target_variant else "unknown",
                final_category,
                locked.pk,
            )
            target_dir.mkdir(parents=True, exist_ok=True)
            final_path = target_dir / _safe_filename(locked.original_file_name)
            if source_path is not None and source_path.is_file():
                if final_path.exists():
                    raise ValidationError("The firmware destination already exists.")
                shutil.move(str(source_path), str(final_path))
                moved_here = True
            elif not final_path.is_file():
                raise ValidationError("The staged firmware file is missing.")
            base_kwargs["stored_file_path"] = str(final_path)
            if not base_kwargs["file_hash"] or not base_kwargs["file_size"]:
                size, digest = _hash_file(final_path)
                base_kwargs["file_size"], base_kwargs["file_hash"] = size, digest

        model_class = FIRMWARE_MODELS[final_category]
        extra: dict[str, Any] = {}
        if final_category in SUBTYPE_CATEGORIES:
            extra["subtype"] = (subtype or "")[:128]
        if final_category == "unclassified":
            extra["reason"] = (unclassified_reason or "unclassified")[:128]
        try:
            if (
                not isinstance(base_kwargs["file_size"], int)
                or isinstance(base_kwargs["file_size"], bool)
                or base_kwargs["file_size"] <= 0
            ):
                raise ValidationError(
                    {"file_size": "A positive file size is required to approve."}
                )
            with transaction.atomic():
                record = model_class.objects.create(**base_kwargs, **extra)
            locked.admin_decision = "approved"
            locked.admin_notes = clean_notes
            locked.category_locked = True
            locked.reviewed_by = admin_user
            locked.reviewed_at = now
            locked.routed_category = final_category
            locked.routed_object_id = record.pk
            locked.chipset = base_kwargs["chipset"]
            locked.file_size = base_kwargs["file_size"]
            locked.file_hash = base_kwargs["file_hash"]
            locked.access_tier = final_tier
            locked.approved_price = final_price
            locked.price_reviewed_by = base_kwargs["price_reviewed_by"]
            locked.price_reviewed_at = base_kwargs["price_reviewed_at"]
            locked.save()
            fulfilled_requests = fulfil_matching_requests(
                record, final_category, admin_user
            )
        except (DatabaseError, ValidationError) as exc:
            if moved_here and final_path is not None and source_path is not None:
                shutil.move(str(final_path), str(source_path))
            if isinstance(exc, IntegrityError):
                raise ValidationError(
                    "A firmware record for this file and build already exists."
                ) from exc
            raise
        transaction.on_commit(
            lambda: _notify(
                locked,
                title="Firmware Approved",
                message=_approval_message(
                    locked, requested_tier, final_tier, clean_notes
                ),
                priority="info",
            )
        )
        transaction.on_commit(
            lambda: announce_approval(locked, record, admin_user, fulfilled_requests)
        )
    logger.info(
        "Firmware %s approved as %s by user %s",
        locked.pk,
        final_category,
        admin_user.pk,
    )
    return record


def reject_pending_firmware(pf: PendingFirmware, admin_user, *, notes: str):
    """Reject a pending upload, delete its staged file and notify the uploader."""
    _require_reviewer(admin_user)
    clean_notes = _clean_notes(notes, required=True)
    with transaction.atomic():
        locked = PendingFirmware.objects.select_for_update().get(pk=pf.pk)
        if locked.admin_decision == "rejected":
            return locked
        if locked.admin_decision != "pending":
            raise ValidationError("This upload is no longer pending review.")
        staged = locked.stored_file_path
        locked.admin_decision = "rejected"
        locked.admin_notes = clean_notes
        locked.reviewed_by = admin_user
        locked.reviewed_at = timezone.now()
        locked.save()
        transaction.on_commit(lambda: _discard_staged_file(staged))
        transaction.on_commit(
            lambda: _notify(
                locked,
                title="Firmware Rejected",
                message=(
                    f'Your firmware upload "{locked.original_file_name}" was '
                    f"rejected. Reason: {clean_notes}"
                ),
                priority="warning",
            )
        )
    logger.info("Firmware %s rejected by user %s", locked.pk, admin_user.pk)
    return locked


def _discard_staged_file(path_text: str) -> None:
    if not path_text:
        return
    path = Path(path_text)
    try:
        if _is_within(path, storage_root() / "pending") and path.is_file():
            path.unlink()
            parent = path.parent
            if not any(parent.iterdir()):
                parent.rmdir()
    except OSError:
        logger.exception("Could not delete rejected firmware file %s", path)


def withdraw_firmware(pf: PendingFirmware, admin_user, *, reason: str):
    """Pull an approved upload back to pending so it can be corrected and re-approved."""
    _require_reviewer(admin_user)
    clean_reason = _clean_notes(reason, required=True)
    with transaction.atomic():
        locked = PendingFirmware.objects.select_for_update().get(pk=pf.pk)
        if locked.admin_decision != "approved":
            raise ValidationError("Only approved uploads can be withdrawn.")
        record = routed_record(locked)
        if record is not None:
            if (
                record.source_type == FirmwareSourceType.STORED
                and record.stored_file_path
            ):
                staged = storage_root() / "pending" / str(uuid.uuid4())
                staged.mkdir(parents=True, exist_ok=True)
                destination = staged / Path(record.stored_file_path).name
                shutil.move(record.stored_file_path, str(destination))
                locked.stored_file_path = str(destination)
            record.delete()
        locked.admin_decision = "pending"
        locked.admin_notes = clean_reason
        locked.category_locked = False
        locked.reviewed_by = admin_user
        locked.reviewed_at = timezone.now()
        locked.routed_category = ""
        locked.routed_object_id = None
        locked.approved_price = None
        locked.price_reviewed_by = None
        locked.price_reviewed_at = None
        locked.save()
    logger.info("Firmware %s withdrawn by user %s", locked.pk, admin_user.pk)
    return locked


def moderate_and_route(
    pf: PendingFirmware,
    decision: str,
    *,
    admin_user,
    category: str | None = None,
    subtype: str | None = None,
    brand: Brand | None = None,
    model: Model | None = None,
    variant: Variant | None = None,
    notes: str = "",
    unclassified_reason: str = "",
    package_format: str | None = None,
):
    """Apply an ``approved`` or ``rejected`` decision to a pending upload."""
    if decision == "approved":
        return approve_pending_firmware(
            pf,
            admin_user,
            category=category,
            subtype=subtype,
            brand=brand,
            model=model,
            variant=variant,
            notes=notes,
            unclassified_reason=unclassified_reason,
            package_format=package_format,
        )
    if decision == "rejected":
        return reject_pending_firmware(pf, admin_user, notes=notes)
    raise ValidationError("Decision must be approved or rejected.")


def submit_verification_report(
    *,
    firmware: BaseFirmware,
    contributor,
    verdict: str,
    method: str,
    details: str,
) -> VerificationReport:
    """Create one bounded member report for an active, staff-approved firmware."""
    if not getattr(contributor, "is_authenticated", False):
        raise PermissionDenied("Sign in before submitting firmware test feedback.")
    if not getattr(contributor, "email_verified_at", None):
        raise PermissionDenied("Verify your email before submitting test feedback.")
    if not isinstance(firmware, BaseFirmware) or not (
        firmware.is_active and firmware.is_verified
    ):
        raise FirmwareUploadError("Only public, staff-approved firmware can be tested.")
    if firmware.uploader_id == contributor.pk:
        raise FirmwareUploadError(
            "You cannot earn rewards for testing your own upload."
        )
    if verdict not in VerificationReport.Verdict.values:
        raise FirmwareUploadError("Choose a supported test outcome.")
    if method not in VerificationReport.TestMethod.values:
        raise FirmwareUploadError("Choose a supported test method.")
    clean_details = details.strip()
    if len(clean_details) < 10 or len(clean_details) > 2000:
        raise FirmwareUploadError(
            "Test feedback must be between 10 and 2,000 characters."
        )

    content_type = ContentType.objects.get_for_model(firmware, for_concrete_model=False)
    tester = TrustedTester.objects.filter(user=contributor, is_active=True).first()
    try:
        with transaction.atomic():
            return VerificationReport.objects.create(
                firmware=(firmware if isinstance(firmware, OfficialFirmware) else None),
                content_type=content_type,
                object_id=firmware.pk,
                contributor=contributor,
                tester=tester,
                verdict=verdict,
                test_details={"method": method, "details": clean_details},
            )
    except IntegrityError as error:
        if VerificationReport.objects.filter(
            contributor=contributor,
            content_type=content_type,
            object_id=firmware.pk,
            status=VerificationReport.Status.SUBMITTED,
        ).exists():
            raise FirmwareUploadError(
                "You already have test feedback awaiting review for this firmware."
            ) from error
        raise


def decide_verification_report(
    report_id,
    reviewer,
    *,
    decision: str,
    notes: str = "",
) -> VerificationReport:
    """Publish or reject a member test report and award eligible rewards once."""
    if not getattr(reviewer, "is_staff", False) or not reviewer.has_perm(
        "firmwares.change_verificationreport"
    ):
        raise PermissionDenied("You may not review firmware test feedback.")
    if decision not in {
        VerificationReport.Status.PUBLISHED,
        VerificationReport.Status.REJECTED,
    }:
        raise ValidationError("Choose publish or reject.")
    clean_notes = _clean_notes(
        notes, required=decision == VerificationReport.Status.REJECTED
    )

    with transaction.atomic():
        report = (
            VerificationReport.objects.select_for_update()
            .select_related("firmware", "contributor", "tester__user", "content_type")
            .get(pk=report_id)
        )
        if report.status == decision:
            return report
        if report.status != VerificationReport.Status.SUBMITTED:
            raise ValidationError("Only submitted test feedback can be reviewed.")
        target = report.firmware_target or report.firmware
        if target is None or not (target.is_active and target.is_verified):
            raise ValidationError(
                "The firmware is no longer publicly available for review."
            )

        report.status = decision
        report.reviewed_by = reviewer
        report.reviewed_at = timezone.now()
        report.review_notes = clean_notes
        report.save(
            update_fields=[
                "status",
                "reviewed_by",
                "reviewed_at",
                "review_notes",
                "updated_at",
            ]
        )

        if decision == VerificationReport.Status.PUBLISHED:
            contributor = report.contributor
            tester = report.tester
            if contributor is None and tester is not None:
                contributor = tester.user
            if contributor is not None:
                target_type = report.content_type or ContentType.objects.get_for_model(
                    target, for_concrete_model=False
                )
                target_reference = (
                    f"{target_type.app_label}.{target_type.model}:{target.pk}"
                )
                from apps.wallet.api import grant_reward

                entry = grant_reward(
                    contributor,
                    "firmware.test_feedback_approved",
                    key=(f"firmware.test_feedback:{contributor.pk}:{target_reference}"),
                    reference=target_reference,
                    context={
                        "report_id": report.pk,
                        "firmware_id": str(target.pk),
                    },
                )
                if entry is not None:
                    VerificationCredit.objects.get_or_create(
                        user=contributor,
                        content_type=target_type,
                        object_id=target.pk,
                        defaults={
                            "firmware": (
                                target if isinstance(target, OfficialFirmware) else None
                            ),
                            "report": report,
                            "credits_earned": entry.amount,
                        },
                    )

                from apps.core.events.bus import event_bus

                event_bus.publish_on_commit(
                    "gamification.award_xp",
                    {
                        "user_id": contributor.pk,
                        "event_key": "firmware.test_feedback_reviewed",
                        "key": (
                            f"firmware.test_feedback_reviewed:{contributor.pk}:"
                            f"{target_reference}"
                        ),
                        "reference": target_reference,
                    },
                )
    return report
