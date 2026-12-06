"""Tests for guide service."""

from collections.abc import Iterable

from django.test import TestCase

from apps.blog.models import PostRevision, PostSource, PostStatus
from apps.firmwares.blog_automation import get_automation_author
from apps.firmwares.chipsets import create_chipset_record
from apps.firmwares.guide_service import generate_guide_for_brand_model
from apps.firmwares.models import (
    Brand,
    Chipset,
    FlashingGuideTemplate,
    FlashingTool,
    FlashingToolCategory,
    GeneratedFlashingGuide,
    Model,
)
from apps.users.models import CustomUser


class FlashingGuideReviewTests(TestCase):
    """Flashing guide review tests."""

    def setUp(self):
        self.author = get_automation_author()
        CustomUser.objects.create_user(
            username="guide-editor",
            email="guide-editor@example.com",
            password="test-password",
            is_staff=True,
        )
        self.brand = Brand.objects.create(name="Guide Brand", slug="guide-brand")
        self.model = Model.objects.create(
            brand=self.brand,
            name="Guide Phone",
            slug="guide-phone",
        )
        self.template = FlashingGuideTemplate.objects.create(
            title_template="Flash {brand} {model}",
            body_template="A practical guide for {brand} {model}. {steps}",
            summary_template="Guide for {brand} {model}",
            guide_type=FlashingGuideTemplate.GuideType.GENERAL,
            brand=self.brand,
            submit_for_review=True,
        )

    def test_auto_submit_creates_a_draft_for_review_and_is_idempotent(self):
        """Auto submit creates a draft for review and is idempotent."""
        guide = generate_guide_for_brand_model(
            self.template,
            self.brand,
            self.model,
        )

        self.assertIsNotNone(guide)
        assert guide is not None
        post = guide.post
        self.assertEqual(post.author, self.author)
        self.assertFalse(post.author.is_staff)
        self.assertEqual(post.status, PostStatus.IN_REVIEW)
        self.assertEqual(post.content_source, PostSource.AUTOMATED)
        self.assertFalse(post.is_published)
        self.assertEqual(PostRevision.objects.filter(post=post).count(), 1)

        duplicate = generate_guide_for_brand_model(
            self.template,
            self.brand,
            self.model,
        )

        self.assertIsNone(duplicate)
        self.assertEqual(GeneratedFlashingGuide.objects.count(), 1)

    def test_brand_wide_guides_are_unique_per_template_and_brand(self):
        """Brand wide guides are unique per template and brand."""
        first = generate_guide_for_brand_model(self.template, self.brand, None)
        second = generate_guide_for_brand_model(self.template, self.brand, None)

        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(GeneratedFlashingGuide.objects.count(), 1)

    def test_guide_tools_respect_every_brand_and_chipset_limit(self):
        """Template tools for another brand or the brand's other vendor are dropped."""
        qualcomm = create_chipset_record(
            vendor="Qualcomm", name="Snapdragon 680", slug="qualcomm-snapdragon-680"
        )
        mediatek = create_chipset_record(
            vendor="MediaTek", name="Helio G99", slug="mediatek-helio-g99"
        )
        self.model.chipset_ref = qualcomm
        self.model.save(update_fields=["chipset_ref"])
        category = FlashingToolCategory.objects.create(name="Guides", slug="guides")
        other_brand = Brand.objects.create(name="Other Brand", slug="other-brand")

        def tool(
            name: str,
            *,
            brands: Iterable[Brand] = (),
            chipsets: Iterable[Chipset] = (),
        ) -> FlashingTool:
            created = FlashingTool.objects.create(
                category=category, name=name, slug=name.lower().replace(" ", "-")
            )
            created.supported_brands.add(*brands)
            created.chipsets.add(*chipsets)
            return created

        fitting = [
            tool("Guide Brand Suite", brands=[self.brand]),
            tool("Qualcomm Loader", chipsets=[qualcomm]),
            tool("Guide Brand QC Service", brands=[self.brand], chipsets=[qualcomm]),
            tool("Platform Tools"),
        ]
        unfitting = [
            tool("Other Brand Suite", brands=[other_brand]),
            tool("MediaTek Loader", chipsets=[mediatek]),
            tool("Guide Brand MTK Service", brands=[self.brand], chipsets=[mediatek]),
        ]
        self.template.body_template = "{tools}"
        self.template.save(update_fields=["body_template"])
        self.template.recommended_tools.set([*fitting, *unfitting])

        guide = generate_guide_for_brand_model(self.template, self.brand, self.model)

        assert guide is not None
        for listed in fitting:
            self.assertIn(listed.name, guide.post.body)
        for dropped in unfitting:
            self.assertNotIn(dropped.name, guide.post.body)
