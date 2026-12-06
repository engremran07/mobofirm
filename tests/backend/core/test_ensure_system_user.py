"""Tests for ensure system user."""

from io import StringIO

import pytest
from allauth.account.models import EmailAddress
from django.core.management import CommandError, call_command

from apps.users.models import CustomUser

pytestmark = pytest.mark.django_db


def test_dry_run_does_not_create_the_automation_account() -> None:
    """Dry run does not create the automation account."""
    output = StringIO()

    call_command(
        "ensure_system_user",
        username="dry-run-automation",
        dry_run=True,
        stdout=output,
    )

    assert "would create" in output.getvalue()
    assert not CustomUser.objects.filter(username="dry-run-automation").exists()


def test_command_refuses_to_rewrite_an_existing_user() -> None:
    """Command refuses to rewrite an existing user."""
    user = CustomUser.objects.create_user(
        username="existing-member",
        email="member@example.test",
        password="Existing-Password-123!",
        is_staff=True,
    )

    with pytest.raises(CommandError, match="non-automation account"):
        call_command("ensure_system_user", username=user.username)

    user.refresh_from_db()
    assert user.is_staff
    assert user.has_usable_password()
    assert user.email == "member@example.test"


def test_command_creates_and_rechecks_a_non_login_automation_account() -> None:
    """Command creates and rechecks a non login automation account."""
    User = CustomUser

    call_command("ensure_system_user", username="safe-automation")
    call_command("ensure_system_user", username="safe-automation")

    user = User.objects.get(username="safe-automation")
    assert User.objects.filter(username="safe-automation").count() == 1
    assert user.email == "safe-automation@automation.invalid"
    assert not user.has_usable_password()
    assert not user.is_staff
    assert not user.is_superuser
    assert not EmailAddress.objects.filter(user=user, verified=True).exists()
