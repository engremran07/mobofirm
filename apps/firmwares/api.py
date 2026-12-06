"""
Firmwares API — DRF viewsets merged from dissolved apps:
  download_links, fw_scraper, fw_verification
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpRequest
from rest_framework import permissions, serializers, viewsets

from apps.core.drf_typing import ModelSerializerMeta
from apps.core.permissions import user_is_staff
from apps.users.request_user import current_user

from . import shortener
from .driver_catalog import (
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
from .models import (
    AdGateLog,
    ChangelogEntry,
    DownloadSession,
    DownloadToken,
    FirmwareDiff,
    HotlinkBlock,
    TestResult,
    TrustedTester,
    VerificationCredit,
    VerificationReport,
)

# ---------------------------------------------------------------------------
# Download links
# ---------------------------------------------------------------------------


class DownloadTokenSerializer(serializers.ModelSerializer):
    token_prefix = serializers.SerializerMethodField()
    firmware_type = serializers.CharField(source="content_type.model", read_only=True)
    firmware_id = serializers.UUIDField(source="object_id", read_only=True)

    class Meta(ModelSerializerMeta):
        model = DownloadToken
        fields = (
            "id",
            "token_prefix",
            "firmware_type",
            "firmware_id",
            "user",
            "status",
            "ad_gate_required",
            "ad_gate_completed",
            "expires_at",
            "used_at",
            "created_at",
        )
        read_only_fields = fields

    def get_token_prefix(self, obj: DownloadToken) -> str:
        # The full token is a bearer secret and is never returned by the API.
        return f"{obj.token[:8]}…"


class DownloadSessionSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = DownloadSession
        fields = (
            "id",
            "token",
            "status",
            "bytes_delivered",
            "started_at",
            "completed_at",
        )
        read_only_fields = ("id", "started_at")


class HotlinkBlockSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = HotlinkBlock
        fields = ("id", "domain", "is_active", "reason", "blocked_count")
        read_only_fields = ("id", "blocked_count")


class AdGateLogSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = AdGateLog
        fields = (
            "id",
            "session",
            "ad_type",
            "ad_network",
            "watched_seconds",
            "completed",
            "created_at",
        )
        read_only_fields = fields


class DownloadTokenViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only view of download tokens; tokens are issued only by the download page."""

    serializer_class = DownloadTokenSerializer
    permission_classes = (permissions.IsAuthenticated,)

    def get_queryset(self):
        queryset = DownloadToken.objects.select_related("content_type")
        user = self.request.user
        if getattr(user, "is_staff", False):
            return queryset
        if isinstance(user, AnonymousUser):
            return queryset.none()
        return queryset.filter(user=user)


class DownloadSessionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = DownloadSession.objects.all()
    serializer_class = DownloadSessionSerializer
    permission_classes = (permissions.IsAdminUser,)


class HotlinkBlockViewSet(viewsets.ModelViewSet):
    queryset = HotlinkBlock.objects.all()
    serializer_class = HotlinkBlockSerializer
    permission_classes = (permissions.IsAdminUser,)


# ---------------------------------------------------------------------------
# Firmware verification API
# ---------------------------------------------------------------------------


class TrustedTesterSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = TrustedTester
        fields = ("id", "user", "fw_count", "avg_rating", "is_active")
        read_only_fields = fields


class VerificationReportSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = VerificationReport
        fields = (
            "id",
            "firmware",
            "device",
            "tester",
            "verdict",
            "status",
            "created_at",
        )
        read_only_fields = ("id", "tester", "status", "created_at")
        extra_kwargs: ClassVar[dict[str, dict[str, bool]]] = {
            "firmware": {"required": True, "allow_null": False}
        }

    def validate_firmware(self, firmware):
        if not (firmware.is_active and firmware.is_verified):
            raise serializers.ValidationError("Firmware is not publicly listed.")
        return firmware


class TestResultSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = TestResult
        fields = ("id", "report", "test_name", "result", "notes")
        read_only_fields = ("id",)


class VerificationCreditSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = VerificationCredit
        fields = (
            "id",
            "user",
            "firmware",
            "report",
            "credits_earned",
            "created_at",
        )
        read_only_fields = fields


class IsReportOwnerOrStaff(permissions.BasePermission):
    """Reads are public; only the tester (while submitted) or staff may change a report."""

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        if user_is_staff(request.user):
            return True
        report_user_id = obj.contributor_id or (
            obj.tester.user_id if obj.tester_id else None
        )
        return report_user_id == request.user.pk and (
            obj.status == VerificationReport.Status.SUBMITTED
        )


class VerificationReportViewSet(viewsets.ModelViewSet):
    serializer_class = VerificationReportSerializer
    permission_classes = (IsReportOwnerOrStaff,)

    def get_queryset(self):
        queryset = VerificationReport.objects.select_related(
            "tester__user", "contributor"
        )
        user = self.request.user
        if isinstance(user, AnonymousUser):
            return queryset.filter(status=VerificationReport.Status.PUBLISHED)
        if user_is_staff(user):
            return queryset
        return queryset.filter(
            Q(status=VerificationReport.Status.PUBLISHED)
            | Q(tester__user=user)
            | Q(contributor=user)
        )

    def perform_create(self, serializer):
        tester = TrustedTester.objects.filter(
            user=current_user(self.request), is_active=True
        ).first()
        if tester is None:
            raise PermissionDenied("Only active trusted testers can submit reports.")
        serializer.save(tester=tester, status=VerificationReport.Status.SUBMITTED)


class TrustedTesterViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = TrustedTester.objects.filter(is_active=True)
    serializer_class = TrustedTesterSerializer
    permission_classes = (permissions.IsAuthenticatedOrReadOnly,)


# ---------------------------------------------------------------------------
# Changelog API
# ---------------------------------------------------------------------------


class ChangelogEntrySerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = ChangelogEntry
        fields = (
            "id",
            "version",
            "title",
            "summary",
            "release_date",
            "is_published",
        )
        read_only_fields = ("id",)


class FirmwareDiffSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = FirmwareDiff
        fields = ("id", "old_firmware", "new_firmware", "diff_text", "generated_at")
        read_only_fields = (
            "id",
            "old_firmware",
            "new_firmware",
            "diff_text",
            "generated_at",
        )


class ChangelogEntryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ChangelogEntry.objects.filter(is_published=True)
    serializer_class = ChangelogEntrySerializer
    permission_classes = (permissions.AllowAny,)


class FirmwareDiffViewSet(viewsets.ReadOnlyModelViewSet):
    """Diffs between publicly listed official firmware only."""

    queryset = FirmwareDiff.objects.filter(
        old_firmware__is_active=True,
        old_firmware__is_verified=True,
        new_firmware__is_active=True,
        new_firmware__is_verified=True,
    )
    serializer_class = FirmwareDiffSerializer
    permission_classes = (permissions.AllowAny,)


# ---------------------------------------------------------------------------
# Service contract for other apps (``AppService.export("firmwares", name)``)
# ---------------------------------------------------------------------------


def shorten_download_url(
    firmware: Any, *, request: HttpRequest | None = None, user: Any = None
) -> str:
    """The link to share for ``firmware``'s external download.

    First-party ``/d/<code>/`` and/or a provider short link when staff enabled them
    (global, brand or firmware setting) and the viewer is routed through the shortener
    (free tier or a package without the ``direct_links`` perk); otherwise the plain
    download page URL. A provider failure falls back automatically, so the result is
    always shareable. ``user`` defaults to ``request.user``. Callers (for example
    distribution share text) must not store the answer as authoritative.
    """
    return shortener.shorten_download_url(firmware, request=request, user=user)


__all__ = [
    "chipsets_for_brand",
    "chipsets_for_model",
    "drivers_for_brand",
    "drivers_for_chipset",
    "drivers_for_model",
    "guides_for_brand",
    "guides_for_chipset",
    "guides_for_model",
    "shorten_download_url",
    "tools_for_brand",
    "tools_for_chipset",
    "tools_for_model",
]
