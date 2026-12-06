"""
Enterprise-grade Account & Social Adapters for the platform.
Integrates OAuth onboarding, trusted social email verification, and safe redirects.
"""

from __future__ import annotations

import logging
from typing import Any

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.internal.stagekit import clear_login
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialApp, SocialLogin
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import (
    ImproperlyConfigured,
    MultipleObjectsReturned,
    ValidationError,
)
from django.http import HttpRequest
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.utils.ip import get_client_ip
from apps.users.models import CustomUser, UsersSettings
from apps.users.services.consent import hash_ip
from apps.users.services.device_gate import device_gate_applied, evaluate_device_policy
from apps.users.services.email_verification import issue_email_verification_code
from apps.users.services.mfa import has_active_totp

logger = logging.getLogger(__name__)


def _safe_reverse(name: str, default: str = "/") -> str:
    """Best-effort reverse that never raises; used for login/onboarding redirects."""
    try:
        return reverse(name)
    except NoReverseMatch:
        logger.warning("reverse(%s) failed - fallback=%s", name, default)
        return default


class CustomAccountAdapter(DefaultAccountAdapter):
    """Account adapter with hardened password rules and trusted social email."""

    # Phone sign-in and verification are not enabled; allauth only calls these when
    # a phone login method is configured, so they fail loudly instead of guessing.
    def get_phone(self, user: Any) -> tuple[str, bool] | None:
        return None

    def get_user_by_phone(self, phone: str) -> Any | None:
        return None

    def set_phone(self, user: Any, phone: str, verified: bool) -> None:
        raise ImproperlyConfigured("Phone numbers are not managed through allauth.")

    def set_phone_verified(self, user: Any, phone: str) -> None:
        raise ImproperlyConfigured("Phone verification is not enabled.")

    def send_verification_code_sms(
        self, user: Any, phone: str, code: str, **kwargs: Any
    ) -> None:
        raise ImproperlyConfigured("SMS verification is not enabled.")

    def send_confirmation_mail(self, request, emailconfirmation, signup):
        email_address = emailconfirmation.email_address
        context = {
            "user": email_address.user,
            "key": emailconfirmation.key,
            "activate_url": self.get_email_confirmation_url(request, emailconfirmation),
        }
        if request is not None:
            context["code"] = issue_email_verification_code(request, email_address)
        email_template = (
            "account/email/email_confirmation_signup"
            if signup
            else "account/email/email_confirmation"
        )
        self.send_mail(email_template, email_address.email, context)

    def save_user(self, request, user, form, commit=True):
        super().save_user(request, user, form, commit=commit)
        if not isinstance(user, CustomUser):
            raise TypeError("Signup produced an unexpected user type.")
        user.manual_signup = True
        user.signup_method = "manual"
        if commit:
            user.save(update_fields=["manual_signup", "signup_method"])
        return user

    def send_mail(self, template_prefix, email, context):
        # Enrich reset/verification emails with timestamp and anonymized requester IP when available.
        context = context or {}
        context.setdefault("now", timezone.now())
        request = context.get("request")
        ip = get_client_ip(request) if request else None
        context["client_ip"] = hash_ip(ip) if ip else None
        return super().send_mail(template_prefix, email, context)

    def is_open_for_signup(self, request: HttpRequest | None) -> bool:
        return bool(UsersSettings.get_solo().enable_signup) and bool(
            getattr(settings, "ENABLE_SIGNUP", True)
        )

    def clean_password(self, password: str, user: Any | None = None) -> str:
        if not isinstance(password, str):
            raise ValidationError(_("Invalid password format."))
        if len(password) < 8:
            raise ValidationError(_("Password must be at least 8 characters long."))
        if password.isdigit():
            raise ValidationError(_("Password cannot be entirely numeric."))
        return super().clean_password(password, user)

    def is_email_verified(self, request: HttpRequest, email: str) -> bool:
        """Trust a verified address only for the signed-in user who owns it."""
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and EmailAddress.objects.filter(
                user=user, email__iexact=email, verified=True
            ).exists()
        ):
            return True
        return super().is_email_verified(request, email)

    def login(self, request: HttpRequest, user: Any) -> None:
        """Establish the session only when the device policy allows it.

        Every allauth sign-in ends here, whatever started it: a social callback,
        an email-confirmation link or code (after the verification stage), or
        sign-up. The password form and the API apply the policy themselves
        (``mark_device_gate_applied``). A refusal that only a second factor could
        lift lets an enrolled person through to the MFA challenge that
        ``EnforceMfaMiddleware`` demands of every session; without an enrolled
        factor it is final. A refusal leaves no session behind.
        """
        if not device_gate_applied(request):
            decision = evaluate_device_policy(request, user)
            if not (
                decision.allowed or (decision.mfa_required and has_active_totp(user))
            ):
                clear_login(request)
                messages.error(request, decision.message)
                raise ImmediateHttpResponse(redirect("users:account_login"))
        super().login(request, user)

    def get_login_redirect_url(self, request: HttpRequest) -> str:
        user = getattr(request, "user", None)
        if user and not getattr(user, "profile_completed", False):
            return _safe_reverse("users:tell_us_about_you", default="/users/profile/")
        return _safe_reverse("users:dashboard", default="/")

    def get_signup_redirect_url(self, request: HttpRequest) -> str:
        """Redirect email signups - show profile prompt if incomplete"""
        user = getattr(request, "user", None)
        if user and not getattr(user, "profile_completed", False):
            return _safe_reverse("users:tell_us_about_you", default="/users/profile/")
        return _safe_reverse("users:dashboard", default="/")

    def get_email_verification_redirect_url(self, email_address) -> str:
        """After email verification, redirect to profile completion if needed"""
        user = getattr(email_address, "user", None)
        if user and not getattr(user, "profile_completed", False):
            return _safe_reverse("users:tell_us_about_you", default="/users/profile/")
        return _safe_reverse("users:dashboard", default="/")


class CustomSocialAccountAdapter(DefaultSocialAccountAdapter):
    """Social adapter that trusts provider email and defers completion to onboarding."""

    def get_app(self, request: HttpRequest, provider, client_id=None):
        try:
            return super().get_app(request, provider, client_id=client_id)
        except MultipleObjectsReturned:
            # Keys saved in the admin (a database row) and keys from the environment
            # both exist: the admin's are the ones a person edited last, so use them.
            apps = self.list_apps(request, provider=provider, client_id=client_id)
            saved = [app for app in apps if app.pk is not None]
            if len(saved) == 1:
                return saved[0]
            logger.error(
                "Social provider %s has %d conflicting apps; keep only one",
                provider,
                len(apps),
            )
            messages.error(
                request,
                _("Social sign-in is misconfigured. Use email and password instead."),
            )
            raise ImmediateHttpResponse(redirect("users:account_login")) from None
        except SocialApp.DoesNotExist as exc:
            logger.error(
                "Social sign-in is unavailable: provider %s is not configured", provider
            )
            messages.error(
                request,
                _(
                    "Social sign-in is not configured. Use email and password "
                    "or contact an administrator."
                ),
            )
            raise ImmediateHttpResponse(redirect("users:account_login")) from exc

    def get_connect_redirect_url(self, request: HttpRequest, socialaccount) -> str:
        logger.debug(
            "Social connect redirect (provider=%s)",
            getattr(socialaccount, "provider", None),
        )
        return _safe_reverse("users:tell_us_about_you", default="/users/profile/")

    def get_signup_redirect_url(self, request: HttpRequest) -> str:
        """Redirect social signups to onboarding if profile not completed"""
        user = getattr(request, "user", None)
        if user and not getattr(user, "profile_completed", False):
            logger.debug("Social signup redirect -> users:tell_us_about_you")
            return _safe_reverse("users:tell_us_about_you", default="/users/profile/")
        logger.debug(
            "Social signup redirect -> users:dashboard (profile already complete)"
        )
        return _safe_reverse("users:dashboard", default="/")

    def pre_social_login(self, request: HttpRequest, sociallogin: SocialLogin) -> None:
        """
        Keep minimal: if the user is already fully onboarded, do nothing.
        Otherwise, let EnforceProfileCompletionMiddleware drive them to the
        tell-us-about-you flow.
        """
        user = getattr(sociallogin, "user", None)
        if (
            user
            and getattr(user, "id", None)
            and getattr(user, "profile_completed", False)
        ):
            return
        logger.debug("pre_social_login: social login requires onboarding.")
