"""Ads admin registrations and import-compatible public names."""

from .admin_affiliate_catalog import (
    AffiliateClickAdmin,
    AffiliateProductAdmin,
    AffiliateProductCategoryAdmin,
    AffiliateProductMatchAdmin,
    AffiliateProductMatchInline,
    AffiliateProviderAdmin,
)
from .admin_affiliate_sources import AffiliateLinkAdmin, AffiliateSourceAdmin
from .admin_common import (
    AUDIT_FIELDSET,
    BADGE_LIVE_STATE,
    BADGE_REVIEW,
    BADGE_STATE,
    BADGE_VIEW_STATUS,
    SOFT_DELETE_FIELDS,
    AuditedModelAdmin,
)
from .admin_delivery import (
    AdEventAdmin,
    AdNetworkAdmin,
    AdUnitAdmin,
    AdUnitInline,
    RewardedAdConfigAdmin,
    RewardedAdGrantAdmin,
    RewardedAdViewAdmin,
    WriteOnlyCredentialsForm,
)
from .admin_placements import (
    AdCreativeAdmin,
    AdCreativeForm,
    AdPlacementAdmin,
    AdPlacementForm,
    CampaignAdmin,
    PlacementAssignmentAdmin,
    PlacementAssignmentInline,
)
from .admin_scans import (
    AutoAdsScanResultAdmin,
    ScanDiscoveryAdmin,
    TemplateAdExclusionAdmin,
)
from .admin_settings import AdsSettingsAdmin, AdsSettingsForm

__all__ = [
    "AUDIT_FIELDSET",
    "BADGE_LIVE_STATE",
    "BADGE_REVIEW",
    "BADGE_STATE",
    "BADGE_VIEW_STATUS",
    "SOFT_DELETE_FIELDS",
    "AdCreativeAdmin",
    "AdCreativeForm",
    "AdEventAdmin",
    "AdNetworkAdmin",
    "AdPlacementAdmin",
    "AdPlacementForm",
    "AdUnitAdmin",
    "AdUnitInline",
    "AdsSettingsAdmin",
    "AdsSettingsForm",
    "AffiliateClickAdmin",
    "AffiliateLinkAdmin",
    "AffiliateProductAdmin",
    "AffiliateProductCategoryAdmin",
    "AffiliateProductMatchAdmin",
    "AffiliateProductMatchInline",
    "AffiliateProviderAdmin",
    "AffiliateSourceAdmin",
    "AuditedModelAdmin",
    "AutoAdsScanResultAdmin",
    "CampaignAdmin",
    "PlacementAssignmentAdmin",
    "PlacementAssignmentInline",
    "RewardedAdConfigAdmin",
    "RewardedAdGrantAdmin",
    "RewardedAdViewAdmin",
    "ScanDiscoveryAdmin",
    "TemplateAdExclusionAdmin",
    "WriteOnlyCredentialsForm",
]
