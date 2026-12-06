"""Tests for regressions."""

import uuid

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase

from apps.blog.models import Post
from apps.firmwares.models import OfficialFirmware
from apps.tags.models import Tag
from apps.tags.models_tagged_item import TaggedItem
from apps.tags.services.tagging_service import TaggingService
from apps.users.models import CustomUser

User = CustomUser


class TaggingRegressions(TestCase):
    """Tagging regressions used by these tests."""

    def setUp(self):
        self.service = TaggingService()
        self.user = User.objects.create_user(
            email="r@r.com", username="r", password="pw"
        )

    def test_content_object_filtering_on_taggeditem(self):
        # Ensure TaggedItem can be filtered by content_type and object_id
        # Note: GenericForeignKey cannot be used directly in filter(),
        # use content_type and object_id instead
        """Content object filtering on taggeditem."""
        post = Post.objects.create(title="R", slug="r", body="x", author=self.user)
        self.service.tag_object(post, "regress")

        # Correct way to filter by content object
        content_type = ContentType.objects.get_for_model(post)
        assert (
            TaggedItem.objects.filter(
                content_type=content_type, object_id=post.pk
            ).count()
            == 1
        )

    def test_tag_slug_collision_race(self):
        # simulate slug collision by creating Tag directly and via service
        """Tag slug collision race."""
        t = Tag.objects.create(name="race-exist", slug="race-exist")
        # now call service to create the same name; should return existing not error
        ti = self.service.tag_object(t, "race-exist", created_by=self.user)
        assert Tag.objects.filter(name="race-exist").exists()
        assert ti is not None

    def test_generic_object_id_accepts_uuid_primary_keys(self):
        """Generic object ID accepts UUID primary keys."""
        firmware = OfficialFirmware(pk=uuid.uuid4())

        tagged_item = self.service.tag_object(firmware, "uuid-firmware")

        assert tagged_item.object_id == str(firmware.pk)
        assert TaggedItem.objects.filter(
            tag=tagged_item.tag,
            content_type=ContentType.objects.get_for_model(OfficialFirmware),
            object_id=firmware.pk,
        ).exists()
