"""Middleware that applies application-registry switches to public routes."""

from __future__ import annotations

from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.utils.deprecation import MiddlewareMixin

from apps.core.app_service import app_enabled, registry_flag_names


class AppSwitchMiddleware(MiddlewareMixin):
    """Make AppRegistry switches authoritative for namespaced app routes."""

    def process_view(
        self,
        request: HttpRequest,
        view_func: Any,
        view_args: tuple[Any, ...],
        view_kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        """Return 404 for routes whose owning application is switched off."""
        del view_func, view_args, view_kwargs
        match = request.resolver_match
        if match is None:
            return None

        app_label = match.app_name
        if request.path_info == "/" or app_label == "firmware_short":
            app_label = "firmwares"

        if app_label in registry_flag_names() and not app_enabled(app_label):
            raise Http404(f"{app_label} is disabled.")
        return None
