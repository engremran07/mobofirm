"""Shared timestamping, soft deletion, and app registry models."""

from __future__ import annotations

import copy

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete, post_save
from django.utils import timezone
from solo.models import SingletonModel

from apps.core.metrics.collector import Metric
from apps.core.utils.request_cache import forget, memoize

REGISTRY_MEMO_KEY = "core.app_registry"


class TimestampedModel(models.Model):
    """Minimal timestamp mixin shared by domain models."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SoftDeleteModel(models.Model):
    """Opt-in soft-delete. Call obj.soft_delete(user) instead of obj.delete()."""

    is_deleted = models.BooleanField(default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="%(class)s_deleted",
    )

    class Meta:
        abstract = True

    def soft_delete(self, user=None, commit: bool = True) -> None:
        self.is_deleted = True
        self.deleted_at = timezone.now()
        if user and not self.deleted_by:
            self.deleted_by = user
        if commit:
            self.save(update_fields=["is_deleted", "deleted_at", "deleted_by"])


class AuditFieldsModel(models.Model):
    """Adds created_by / updated_by FKs to AUTH_USER_MODEL."""

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="%(class)s_created",
    )
    created_by_id: int | None
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="%(class)s_updated",
    )
    updated_by_id: int | None

    class Meta:
        abstract = True


class AppRegistry(SingletonModel):
    """Controls which installed application APIs are available."""

    ads_enabled = models.BooleanField(default=True)
    blog_enabled = models.BooleanField(default=True)
    comments_enabled = models.BooleanField(default=True)
    devices_enabled = models.BooleanField(
        default=True,
        help_text=(
            "Kept for completeness only: device registration and enforcement are "
            "never switched off by this flag. Use 'device identity' to pause "
            "automatic registration."
        ),
    )
    firmwares_enabled = models.BooleanField(default=True)
    tags_enabled = models.BooleanField(default=True)
    users_enabled = models.BooleanField(default=True)
    device_identity_enabled = models.BooleanField(
        default=True,
        help_text="Register a device automatically when a signed-in visitor arrives.",
    )
    storage_enabled = models.BooleanField(default=True)
    seo_enabled = models.BooleanField(default=True)
    pages_enabled = models.BooleanField(default=True)
    shop_enabled = models.BooleanField(default=True)
    marketplace_enabled = models.BooleanField(default=True)
    wallet_enabled = models.BooleanField(default=True)
    referral_enabled = models.BooleanField(default=True)
    consent_enabled = models.BooleanField(default=True)
    gamification_enabled = models.BooleanField(default=True)
    bounty_enabled = models.BooleanField(default=True)
    distribution_enabled = models.BooleanField(default=True)
    promotions_enabled = models.BooleanField(default=True)

    class Meta(SingletonModel.Meta):
        verbose_name = "Application Registry"

    def __str__(self) -> str:
        return "Application Registry"

    @classmethod
    def get_solo(cls) -> AppRegistry:
        """The registry row, read once per request (``apps.core.utils.request_cache``).

        Every reader (``app_enabled``, ``AppService``, context processors, signal
        receivers) shares one query per request. Callers get their own copy, so
        editing the returned instance (an admin form) never leaks into other readers;
        saving or deleting the row drops the memo. Outside a request every call reads
        the database.
        """
        shared = memoize(REGISTRY_MEMO_KEY, super().get_solo)
        return copy.copy(shared)


def _forget_registry(**_kwargs: object) -> None:
    forget(REGISTRY_MEMO_KEY)
    from apps.core.app_service import AppService

    AppService.clear()


post_save.connect(
    _forget_registry,
    sender=AppRegistry,
    weak=False,
    dispatch_uid="core.app_registry.forget.save",
)
post_delete.connect(
    _forget_registry,
    sender=AppRegistry,
    weak=False,
    dispatch_uid="core.app_registry.forget.delete",
)


class SearchSettings(SingletonModel):
    """Staff-editable behaviour of the unified search and the popular blocks."""

    popular_enabled = models.BooleanField(
        default=True,
        help_text="Show 'Popular models', 'Popular firmware' and 'Popular articles'.",
    )
    popular_window_days = models.PositiveSmallIntegerField(
        default=30,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Downloads and views of the last N days decide what is popular.",
    )
    popular_limit = models.PositiveSmallIntegerField(
        default=6,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
        help_text="How many entries each popular block lists.",
    )
    popular_cache_minutes = models.PositiveSmallIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(1440)],
        help_text="How long a computed popular list is reused before recomputing.",
    )

    class Meta(SingletonModel.Meta):
        verbose_name = "Search and popularity settings"
        verbose_name_plural = "Search and popularity settings"

    def __str__(self) -> str:
        return "Search and popularity settings"


__all__ = [
    "AppRegistry",
    "AuditFieldsModel",
    "Metric",
    "SearchSettings",
    "SoftDeleteModel",
    "TimestampedModel",
]
