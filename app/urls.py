"""Root URL configuration for Mobofirm."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.generic import RedirectView

from apps.core import pwa_views
from apps.firmwares.public_views import library_hub
from apps.users.views import password_reset_entry

from . import health, views

urlpatterns = [
    path("manifest.webmanifest", pwa_views.manifest, name="pwa_manifest"),
    path("offline/", pwa_views.offline, name="pwa_offline"),
    path("sw.js", pwa_views.worker, name="pwa_worker"),
    path("", library_hub, name="home"),
    path("admin/", admin.site.urls),
    path(
        "accounts/profile/",
        RedirectView.as_view(pattern_name="users:profile", permanent=False),
        name="account_profile_compat",
    ),
    # Stock allauth entry points skip the app's rate limit, reCAPTCHA, device
    # policy and MFA handling, so they are redirected or closed.
    path(
        "accounts/login/",
        RedirectView.as_view(pattern_name="users:account_login", query_string=True),
    ),
    path(
        "accounts/signup/",
        RedirectView.as_view(pattern_name="users:account_signup", query_string=True),
    ),
    path("accounts/google/login/token/", views.disabled_endpoint),
    path("accounts/password/reset/", password_reset_entry),
    path("accounts/", include("allauth.urls")),
    path("health/live/", health.liveness, name="health-live"),
    path("health/ready/", health.readiness, name="health-ready"),
    path("search/", include("apps.core.search.urls")),
    path("users/", include("apps.users.urls")),
    path("devices/", include("apps.devices.urls")),
    path("firmwares/", include("apps.firmwares.urls")),
    # First-party short links for external firmware downloads (/d/<code>/).
    path("d/", include("apps.firmwares.urls_short")),
    path("tags/", include("apps.tags.urls")),
    path("ads/", include("apps.ads.urls")),
    path("blog/", include("apps.blog.urls")),
    path("comments/", include("apps.comments.urls")),
    path("", include("apps.seo.urls_root")),
    path("seo/", include("apps.seo.urls")),
    path("help/", include("apps.pages.urls")),
    path(
        "pages/",
        RedirectView.as_view(
            pattern_name="pages:index", permanent=True, query_string=True
        ),
        name="legacy_pages_index",
    ),
    path(
        "pages/<slug:slug>/",
        RedirectView.as_view(
            pattern_name="pages:page", permanent=True, query_string=True
        ),
        name="legacy_pages_detail",
    ),
    path("storage/", include("apps.storage.urls")),
    # Pricing (the shop app) lives under /pricing/; old /shop/... addresses redirect.
    path("pricing/", include("apps.shop.urls")),
    re_path(r"^shop/", views.legacy_shop_redirect),
    path("marketplace/", include("apps.marketplace.urls")),
    path("wallet/", include("apps.wallet.urls")),
    path("referral/", include("apps.referral.urls")),
    path("offers/", include("apps.promotions.urls")),
    path("files/", include("apps.users.urls_library")),
    path("contributions/", include("apps.users.urls_contributions")),
    path("consent/", include("apps.consent.urls")),
    path("", include("apps.gamification.urls")),
    path("bounty/", include("apps.bounty.urls")),
    path("go/", include("apps.distribution.urls")),
    path("feeds/", include("apps.distribution.urls_feeds")),
    path("site/", include("apps.site_settings.urls")),
    # Last: its catch-all verification-file pattern must never shadow another route.
    path("", include("apps.site_settings.urls_root")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler400 = "apps.core.views.error_400_view"
handler403 = "apps.core.views.error_403_view"
handler404 = "apps.core.views.error_404_view"
handler500 = "apps.core.views.error_500_view"
