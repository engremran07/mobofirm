"""Cache and vary policies for server-rendered frontend responses."""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponseBase
from django.utils.cache import patch_cache_control, patch_vary_headers


class FrontendResponsePolicyMiddleware:
    """Keep HTMX variants separate and prevent caching authenticated HTML."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        response = self.get_response(request)
        return self.process_response(request, response)

    def process_response(
        self, request: HttpRequest, response: HttpResponseBase
    ) -> HttpResponseBase:
        """Apply cache and representation-variation headers to HTML."""
        if not response.get("Content-Type", "").startswith("text/html"):
            return response

        patch_vary_headers(response, ("HX-Request", "HX-Request-Type"))
        if request.user.is_authenticated:
            # Merge, so a view's own directives (e.g. never_cache) are kept.
            patch_cache_control(response, private=True, no_store=True)
        return response
