"""Install the project's custom Django admin site."""

from django.contrib.admin.apps import AdminConfig


class MobofirmAdminConfig(AdminConfig):
    """Install the project's ``AdminSite`` as ``admin.site``."""

    default_site = "apps.core.admin_site.MobofirmAdminSite"
