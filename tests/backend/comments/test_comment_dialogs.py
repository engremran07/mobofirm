"""Comments-owned moderation dialogs: reject and mark as spam, with a note."""

from __future__ import annotations

from typing import TypedDict

from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from django.urls import reverse

from apps.blog.models import Post, PostStatus
from apps.comments.models import Comment
from apps.users.models import CustomUser


class HtmxExtra(TypedDict):
    """HTMX extra used by these tests."""

    HTTP_HX_REQUEST: str


HTMX = HtmxExtra(HTTP_HX_REQUEST="true")


class ModerationDialogTests(TestCase):
    """Moderation dialog tests."""

    def setUp(self):
        user_model = CustomUser
        self.author = user_model.objects.create_user(
            username="md-author", email="md-author@example.test"
        )
        self.moderator = user_model.objects.create_user(
            username="md-moderator", email="md-moderator@example.test", is_staff=True
        )
        self.moderator.user_permissions.add(
            Permission.objects.get(codename="change_comment")
        )
        post = Post.objects.create(
            title="Moderated dialog post",
            body="<p>A post with moderated comments.</p>",
            author=self.author,
            status=PostStatus.PUBLISHED,
        )
        self.comment = Comment.objects.create(
            post=post, user=self.author, body="Buy cheap watches", status="pending"
        )
        self.client.force_login(self.moderator)

    def url(self, action: str) -> str:
        """Return URL."""
        return reverse(
            "comments:moderation_dialog",
            kwargs={"comment_id": self.comment.pk, "action": action},
        )

    def test_reject_dialog_shows_the_comment_and_records_the_note(self):
        """Reject dialog shows the comment and records the note."""
        page = self.client.get(self.url("reject"), **HTMX)
        self.assertContains(page, "Reject this comment?")
        self.assertContains(page, "Buy cheap watches")
        self.assertContains(page, "csrfmiddlewaretoken")

        response = self.client.post(self.url("reject"), {"reason": "Off topic"}, **HTMX)

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], reverse("comments:moderation_queue"))
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.status, Comment.Status.REJECTED)
        self.assertEqual(self.comment.moderation_flags["decision"]["note"], "Off topic")

    def test_spam_dialog_marks_spam_without_a_note(self):
        """Spam dialog marks spam without a note."""
        response = self.client.post(self.url("spam"), {}, **HTMX)
        self.assertEqual(response.status_code, 204)
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.status, Comment.Status.SPAM)

    def test_overlong_note_is_rejected_inside_the_dialog(self):
        """Overlong note is rejected inside the dialog."""
        response = self.client.post(self.url("reject"), {"reason": "x" * 1001}, **HTMX)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "invalid-feedback")
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.status, Comment.Status.PENDING)

    def test_approve_is_not_a_dialog_and_unknown_actions_are_not_found(self):
        """Approve is not a dialog and unknown actions are not found."""
        self.assertEqual(self.client.get(self.url("approve"), **HTMX).status_code, 404)
        self.assertEqual(self.client.get(self.url("delete"), **HTMX).status_code, 404)

    def test_permission_and_csrf_are_enforced(self):
        """Permission and CSRF are enforced."""
        member = Client()
        member.force_login(
            CustomUser.objects.create_user(
                username="md-member", email="md-member@example.test", is_staff=True
            )
        )
        self.assertEqual(member.get(self.url("reject"), **HTMX).status_code, 403)
        self.assertEqual(member.post(self.url("reject"), **HTMX).status_code, 403)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.moderator)
        self.assertEqual(strict.post(self.url("reject"), **HTMX).status_code, 403)
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.status, Comment.Status.PENDING)

    def test_queue_page_opens_the_dialogs(self):
        """Queue page opens the dialogs."""
        page = self.client.get(reverse("comments:moderation_queue"))
        self.assertContains(page, f'hx-get="{self.url("reject")}"')
        self.assertContains(page, f'hx-get="{self.url("spam")}"')
        self.assertContains(page, 'value="approve"')
