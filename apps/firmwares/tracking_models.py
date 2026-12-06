# Firmware Tracking and Analytics Models
"""
COMPREHENSIVE FIRMWARE ANALYTICS SYSTEM
========================================

Models for tracking user interactions, trending analysis, and request management:

1. FirmwareView - Individual page views with session tracking (for trending calculations)
2. FirmwareDownloadAttempt - Download tracking including failures (critical for SA quota accuracy)
3. FirmwareRequest - User requests for missing firmwares (prioritization insights)
4. FirmwareStats - Aggregated daily statistics (optimized for dashboard queries)

Key Features:
- Generic FK support for all firmware types (Official, Engineering, etc.)
- Atomic operations to prevent race conditions
- Optimized indexes for high-write volume
- Daily aggregation via Celery (see tasks.py)
- Powers homepage trending widgets

Performance Notes:
- Views/downloads logged async via Celery tasks (non-blocking)
- Stats aggregated daily to reduce query load
- 90-day data retention (configurable)
"""

from typing import TYPE_CHECKING, ClassVar

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils import timezone

from apps.core.utils.ip import get_client_ip

from .references import ref_kwargs
from .tracking_privacy import daily_identifier_hash

if TYPE_CHECKING:
    from django.db.models.fields.related_descriptors import RelatedManager

FIRMWARE_REQUEST_TYPES: list[tuple[str, str]] = [
    ("official", "Official"),
    ("engineering", "Service / Engineering"),
    ("readback", "Readback"),
    ("modified", "Modified"),
    ("other", "Other"),
]
FIRMWARE_REQUEST_URGENCIES: list[tuple[int, str]] = [
    (1, "Low"),
    (2, "Normal"),
    (3, "High"),
    (4, "Urgent"),
]


class FirmwareLinkReport(models.Model):
    """A user report that an approved external firmware link needs review."""

    class Reason(models.TextChoices):
        BROKEN = "broken", "Link is broken or unavailable"
        REMOVED = "removed", "File was removed"
        WRONG_FILE = "wrong_file", "Link opens the wrong file"
        OTHER = "other", "Other issue"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        REVIEWED = "reviewed", "Reviewed"
        INVALID = "invalid", "Not a valid report"

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField()
    firmware = GenericForeignKey("content_type", "object_id")
    firmware_name = models.CharField(max_length=255)
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="firmware_link_reports",
    )
    reason = models.CharField(max_length=20, choices=Reason.choices)
    if TYPE_CHECKING:

        def get_reason_display(self) -> str: ...

    details = models.CharField(max_length=1000, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.OPEN, db_index=True
    )
    staff_notes = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "firmwares_link_report"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["content_type", "object_id"]),
            models.Index(fields=["status", "-created_at"]),
        ]
        ordering: ClassVar[list[str]] = ["-created_at"]
        verbose_name = "External firmware link report"
        verbose_name_plural = "External firmware link reports"

    def __str__(self) -> str:
        return f"{self.get_reason_display()} ({self.object_id})"


class FirmwareView(models.Model):
    """Track individual firmware views for analytics - optimized for high write volume"""

    # GenericForeignKey to support all firmware types (Official, Engineering, etc.)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField()  # Firmware ID
    firmware = GenericForeignKey("content_type", "object_id")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="User who viewed (null for anonymous)",
    )
    session_key = models.CharField(
        max_length=40, db_index=True, help_text="For anonymous tracking"
    )
    ip_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Day-scoped HMAC of the client IP for analytics.",
    )
    user_agent_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Day-scoped HMAC of the User-Agent for analytics.",
    )
    referer = models.URLField(max_length=500, blank=True)
    viewed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "firmwares_view_log"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["content_type", "object_id", "-viewed_at"]
            ),  # Quick lookups per firmware
            models.Index(fields=["-viewed_at"]),  # Trending queries
        ]
        ordering: ClassVar[list[str]] = ["-viewed_at"]

    @classmethod
    def log_view(cls, firmware, user=None, session_key=None, request=None):
        """Convenient method to log a view with optional request context"""
        data = {
            **ref_kwargs(firmware),
            "user": user,
            "session_key": session_key or "",
        }

        if request:
            day = timezone.localdate()
            data.update(
                {
                    "ip_hash": daily_identifier_hash(
                        get_client_ip(request), kind="ip", day=day
                    ),
                    "user_agent_hash": daily_identifier_hash(
                        request.META.get("HTTP_USER_AGENT", "")[:255],
                        kind="user_agent",
                        day=day,
                    ),
                    "referer": request.META.get("HTTP_REFERER", "")[:500],
                }
            )

        return cls.objects.create(**data)


class FirmwareDownloadAttempt(models.Model):
    """Track download attempts including failures - critical for storage analytics"""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField()
    firmware = GenericForeignKey("content_type", "object_id")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        help_text="User who attempted download",
    )

    # Storage integration (if using storage app)
    storage_session_id = models.UUIDField(
        null=True, blank=True, help_text="UserDownloadSession ID if applicable"
    )
    session = models.ForeignKey(
        "firmwares.DownloadSession",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="attempts",
        help_text="The download session (transfer lease) this attempt belongs to",
    )

    # Status tracking
    STATUS_CHOICES: ClassVar[list[tuple[str, str]]] = [
        ("initiated", "Initiated"),
        ("preparing", "Preparing"),
        ("ready", "Ready"),
        ("downloading", "Downloading"),
        ("completed", "Completed"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    ]
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="initiated", db_index=True
    )

    initiated_at = models.DateTimeField(auto_now_add=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    external_link_served_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When an external firmware URL was authorized and served.",
    )
    external_link_size_bytes = models.BigIntegerField(
        default=0,
        help_text="Listed external firmware size counted toward guest volume limits.",
    )

    failure_reason = models.CharField(max_length=500, blank=True)
    bytes_transferred = models.BigIntegerField(
        default=0, help_text="Actual bytes downloaded"
    )

    ip_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Day-scoped HMAC of the client IP for analytics.",
    )

    class Meta:
        db_table = "firmwares_download_attempt"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["content_type", "object_id", "-initiated_at"]),
            models.Index(fields=["status", "-initiated_at"]),
            models.Index(fields=["-initiated_at"]),
            models.Index(
                fields=["user", "external_link_served_at"],
                name="fw_ext_dl_user_time_idx",
            ),
            models.Index(
                fields=["session", "external_link_served_at"],
                name="fw_ext_dl_session_time_idx",
            ),
        ]
        ordering: ClassVar[list[str]] = ["-initiated_at"]

    def mark_completed(self, bytes_transferred=0):
        """Mark download as successfully completed"""
        self.status = "completed"
        self.completed_at = timezone.now()
        self.bytes_transferred = bytes_transferred
        self.save(update_fields=["status", "completed_at", "bytes_transferred"])

    def mark_failed(self, reason):
        """Mark download as failed with reason"""
        self.status = "failed"
        self.failed_at = timezone.now()
        self.failure_reason = reason[:500]
        self.save(update_fields=["status", "failed_at", "failure_reason"])


class FirmwareRequest(models.Model):
    """User requests for firmwares that don't exist yet - valuable for prioritization"""

    id: int

    if TYPE_CHECKING:
        supporters: "RelatedManager[FirmwareRequestSupport]"

    brand = models.ForeignKey(
        "firmwares.Brand", on_delete=models.CASCADE, related_name="requests"
    )
    model = models.ForeignKey(
        "firmwares.Model",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="requests",
    )
    variant_name = models.CharField(
        max_length=200, blank=True, help_text="Requested variant (may not exist yet)"
    )

    firmware_type = models.CharField(
        max_length=50,
        choices=FIRMWARE_REQUEST_TYPES,
        default="official",
    )

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="firmware_requests",
    )

    description = models.TextField(blank=True, help_text="Additional details from user")
    urgency = models.IntegerField(
        default=1,
        choices=FIRMWARE_REQUEST_URGENCIES,
        help_text="User-indicated urgency",
    )

    # Tracking
    request_count = models.IntegerField(
        default=1, help_text="Number of users who requested this"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    last_requested_at = models.DateTimeField(auto_now=True)

    # Status
    STATUS_CHOICES: ClassVar[list[tuple[str, str]]] = [
        ("open", "Open"),
        ("in_progress", "In Progress"),
        ("fulfilled", "Fulfilled"),
        ("rejected", "Rejected"),
    ]
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="open", db_index=True
    )
    fulfilled_firmware_ct = models.ForeignKey(
        "contenttypes.ContentType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Content type of firmware that fulfilled this",
    )
    fulfilled_firmware_id = models.UUIDField(null=True, blank=True)
    fulfilled_at = models.DateTimeField(null=True, blank=True)
    admin_notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="firmware_request_reviews",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "firmwares_request"
        verbose_name = "Firmware request"
        verbose_name_plural = "Firmware requests (review)"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["status", "-request_count"]
            ),  # Most requested open items
            models.Index(fields=["brand", "model", "status"]),
            models.Index(fields=["-created_at"]),
        ]
        unique_together: ClassVar[list[tuple[str, ...]]] = [
            ("brand", "model", "variant_name", "firmware_type")
        ]  # Prevent duplicates
        ordering: ClassVar[list[str]] = ["-request_count", "-last_requested_at"]

    def __str__(self):
        model_str = f"/{self.model.name}" if self.model else ""
        variant_str = f"/{self.variant_name}" if self.variant_name else ""
        return f"{self.brand.name}{model_str}{variant_str} ({self.firmware_type}) - {self.request_count} requests"

    def increment_request(self):
        """Increment request count when another user requests same firmware"""
        from django.db.models import F

        self.__class__.objects.filter(id=self.id).update(
            request_count=F("request_count") + 1, last_requested_at=timezone.now()
        )
        self.refresh_from_db()


class FirmwareRequestSupport(models.Model):
    """One signed-in user asking for a firmware request (the request's demand)."""

    request = models.ForeignKey(
        FirmwareRequest, on_delete=models.CASCADE, related_name="supporters"
    )
    request_id: int
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="firmware_request_supports",
    )
    user_id: int
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["request", "user"], name="firmware_request_support_unique"
            )
        ]

    def __str__(self) -> str:
        return f"{self.user_id} supports request {self.request_id}"


class FirmwareStats(models.Model):
    """Aggregated daily statistics per firmware - optimized for dashboard queries"""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField()
    firmware = GenericForeignKey("content_type", "object_id")

    date = models.DateField(db_index=True, help_text="Stats for this date")

    # Daily metrics
    view_count = models.IntegerField(default=0)
    unique_visitors = models.IntegerField(default=0)
    download_attempts = models.IntegerField(default=0)
    successful_downloads = models.IntegerField(default=0)
    failed_downloads = models.IntegerField(default=0)
    bytes_transferred = models.BigIntegerField(default=0)

    # Calculated metrics
    conversion_rate = models.FloatField(
        default=0.0, help_text="Downloads / Views percentage"
    )
    success_rate = models.FloatField(
        default=0.0, help_text="Successful / Total attempts percentage"
    )

    class Meta:
        db_table = "firmwares_stats"
        unique_together: ClassVar[list[tuple[str, ...]]] = [
            ("content_type", "object_id", "date")
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["date", "-view_count"]),  # Trending by date
            models.Index(fields=["date", "-download_attempts"]),
            models.Index(fields=["content_type", "object_id", "date"]),
        ]
        ordering: ClassVar[list[str]] = ["-date"]

    def calculate_rates(self):
        """Recalculate conversion and success rates"""
        self.conversion_rate = (
            (self.successful_downloads / self.view_count * 100)
            if self.view_count > 0
            else 0.0
        )
        self.success_rate = (
            (self.successful_downloads / self.download_attempts * 100)
            if self.download_attempts > 0
            else 0.0
        )
        self.save(update_fields=["conversion_rate", "success_rate"])

    @classmethod
    def aggregate_for_date(cls, date, firmware_ct, firmware_id):
        """Aggregate raw logs into daily stats (run by Celery task)"""
        from django.db.models import Sum

        # Get or create stats record
        stats, _created = cls.objects.get_or_create(
            content_type=firmware_ct, object_id=firmware_id, date=date
        )

        # Count views
        views = FirmwareView.objects.filter(
            content_type=firmware_ct, object_id=firmware_id, viewed_at__date=date
        )
        stats.view_count = views.count()
        stats.unique_visitors = (
            views.values("user").distinct().count()
            + views.filter(user__isnull=True).values("session_key").distinct().count()
        )

        # Count downloads
        downloads = FirmwareDownloadAttempt.objects.filter(
            content_type=firmware_ct, object_id=firmware_id, initiated_at__date=date
        )
        stats.download_attempts = downloads.count()
        stats.successful_downloads = downloads.filter(
            status__in=["downloading", "completed"]
        ).count()
        stats.failed_downloads = downloads.filter(status="failed").count()
        stats.bytes_transferred = (
            downloads.aggregate(total=Sum("bytes_transferred"))["total"] or 0
        )

        stats.calculate_rates()
        return stats
