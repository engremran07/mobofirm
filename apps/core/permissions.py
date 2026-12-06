"""Typed access checks for ``request.user``.

``request.user`` is either the project's user model or ``AnonymousUser``; Django's type
stubs describe the former as ``AbstractBaseUser``, which declares no permission API.
These helpers keep each check on Django's own ``has_perm`` implementation.
"""

from __future__ import annotations

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser, PermissionsMixin
from django.db.models import Model


def user_has_perm(
    user: AbstractBaseUser | AnonymousUser, perm: str, obj: Model | None = None
) -> bool:
    """Return whether ``user`` holds ``perm``; users without a permission API hold none."""
    if isinstance(user, (AnonymousUser, PermissionsMixin)):
        return user.has_perm(perm, obj)
    return False


def user_is_staff(user: AbstractBaseUser | AnonymousUser) -> bool:
    """Return whether ``user`` may use the staff console."""
    return bool(getattr(user, "is_staff", False))


def user_is_superuser(user: AbstractBaseUser | AnonymousUser) -> bool:
    """Return whether ``user`` is a superuser."""
    return bool(getattr(user, "is_superuser", False))
