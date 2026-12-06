"""Tests for chipsets."""

from __future__ import annotations

from collections.abc import Iterable

from django.test import TestCase

from apps.firmwares.chipsets import (
    NormalizedChipset,
    canonical_vendor,
    create_chipset_record,
    normalize_chipset,
    resolve_chipset,
    vendor_for,
)
from apps.firmwares.driver_catalog import (
    compatible_tools,
    models_for_tool,
    tools_for_chipset,
    tools_for_chipset_vendor,
    tools_for_model,
)
from apps.firmwares.models import (
    Brand,
    Chipset,
    FlashingTool,
    FlashingToolCategory,
    Model,
    Variant,
)
from apps.firmwares.tool_matcher import resolve_chipset as resolve_device_chipset


def _chipset_of(case: TestCase, device: Model | Variant) -> Chipset:
    chipset = device.chipset_ref
    if chipset is None:
        case.fail(f"{device!r} should reference a chipset.")
    return chipset


class NormalizationTests(TestCase):
    """Normalization tests."""

    def normalized(self, raw: str) -> NormalizedChipset:
        """Return normalized."""
        result = normalize_chipset(raw)
        if result is None:
            self.fail(f"{raw!r} should normalise to a chipset.")
        return result

    def test_vendor_family_and_name_are_extracted(self):
        """Vendor family and name are extracted."""
        cases = {
            "Mediatek Helio G100 Ultra (6nm)": (
                "MediaTek",
                "Helio",
                "Helio G100 Ultra",
                "mediatek-helio-g100-ultra",
            ),
            "Qualcomm Snapdragon 8 Gen 3": (
                "Qualcomm",
                "Snapdragon",
                "Snapdragon 8 Gen 3",
                "qualcomm-snapdragon-8-gen-3",
            ),
            "MediaTek MT6739": ("MediaTek", "", "MT6739", "mediatek-mt6739"),
            "Exynos 2400": ("Samsung", "Exynos", "Exynos 2400", "samsung-exynos-2400"),
            "Unisoc T618": ("Unisoc", "Unisoc T", "T618", "unisoc-t618"),
        }
        for raw, (vendor, family, name, slug) in cases.items():
            with self.subTest(raw=raw):
                normalized = self.normalized(raw)
                self.assertEqual(
                    (
                        normalized.vendor,
                        normalized.family,
                        normalized.name,
                        normalized.slug,
                    ),
                    (vendor, family, name, slug),
                )

    def test_noise_empty_and_single_unknown_words_do_not_create_chipsets(self):
        """Noise empty and single unknown words do not create chipsets."""
        self.assertIsNone(normalize_chipset(""))
        self.assertIsNone(normalize_chipset("   "))
        self.assertIsNone(normalize_chipset("Technology"))
        self.assertEqual(vendor_for("Technology"), "")
        self.assertEqual(vendor_for("Snapdragon 680"), "Qualcomm")

    def test_unsupported_vendors_and_non_mobile_intel_parts_are_not_chipsets(self):
        """Unsupported vendors and non mobile intel parts are not chipsets."""
        for raw in (
            "Acme X1 Pro",
            "Intel Core i5",
            "Intel i7-5200U",
            "Intel 3215U",
            "Intel N6211",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(normalize_chipset(raw))
                self.assertIsNone(resolve_chipset(raw))
        self.assertFalse(Chipset.objects.exists())

    def test_phone_and_tablet_vendor_aliases_normalize_to_canonical_rows(self):
        """Phone and tablet vendor aliases normalize to canonical rows."""
        cases = {
            "ASR8662": ("ASR Microelectronics", "", "8662"),
            "Intel Atom Z2560": ("Intel", "Atom", "Atom Z2560"),
            "Intel BYT Z3745": ("Intel", "Atom", "Atom Z3745"),
            "Intel BYZT Z3745": ("Intel", "Atom", "Atom Z3745"),
            "Intel Z3735F": ("Intel", "Atom", "Atom Z3735F"),
            "NVidia Tegra X1 T210": ("NVIDIA", "Tegra", "Tegra X1 T210"),
            "Samsung s5e8835": ("Samsung", "", "s5e8835"),
            "QTI QCS6690": ("Qualcomm", "", "QCS6690"),
            "TI OMAP4430": ("Texas Instruments", "OMAP", "OMAP4430"),
            "Marvell PX986": ("Marvell", "", "PXA986"),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                normalized = self.normalized(raw)
                self.assertEqual(
                    (normalized.vendor, normalized.family, normalized.name), expected
                )

    def test_known_non_phone_tablet_soc_families_stay_unrecognized(self):
        """Known non phone tablet soc families stay unrecognized."""
        for raw in (
            "Amlogic S905X",
            "Realtek RTD1295",
            "NXP i.MX8M-Mini",
            "DSP Group DBMD2",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(normalize_chipset(raw))

    def test_rda_and_spreadtrum_resolve_to_unisoc_and_preserve_source_names(self):
        """Rda and spreadtrum resolve to unisoc and preserve source names."""
        self.assertEqual(canonical_vendor("RDA"), "Unisoc")
        self.assertEqual(canonical_vendor("RDA Microelectronics"), "Unisoc")
        self.assertEqual(canonical_vendor("Spreadtrum"), "Unisoc")
        self.assertEqual(canonical_vendor("UNISOC"), "Unisoc")
        self.assertEqual(canonical_vendor("Intel"), "Intel")
        self.assertEqual(canonical_vendor("QTI"), "Qualcomm")

        spreadtrum = resolve_chipset("Spreadtrum SC9863A")
        rda = resolve_chipset("RDA Microelectronics SC9863A")
        unisoc = resolve_chipset("UNISOC SC9863A")
        assert spreadtrum is not None and rda is not None and unisoc is not None

        self.assertEqual(spreadtrum.pk, rda.pk)
        self.assertEqual(spreadtrum.pk, unisoc.pk)
        spreadtrum.refresh_from_db()
        self.assertIn("Spreadtrum SC9863A", spreadtrum.aliases)
        self.assertIn("RDA Microelectronics SC9863A", spreadtrum.aliases)
        self.assertEqual(spreadtrum.vendor.name, "Unisoc")
        self.assertTrue(
            {"spreadtrum", "sprd", "rda", "rda microelectronics"}.issubset(
                set(spreadtrum.vendor.aliases)
            )
        )

        apple = resolve_chipset("Apple A17 Pro")
        assert apple is not None
        self.assertEqual(apple.vendor.os_family, "ios")


class ResolutionTests(TestCase):
    """Resolution tests."""

    def test_equivalent_spellings_resolve_to_one_chipset_and_remember_aliases(self):
        """Equivalent spellings resolve to one chipset and remember aliases."""
        first = resolve_chipset("Mediatek Helio G100 Ultra (6nm)")
        second = resolve_chipset("MediaTek Helio G100 Ultra")
        third = resolve_chipset("mediatek helio g100 ultra (6 nm)")
        assert first is not None and second is not None and third is not None

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.pk, third.pk)
        self.assertEqual(Chipset.objects.count(), 1)
        first.refresh_from_db()
        self.assertIn("Mediatek Helio G100 Ultra (6nm)", first.aliases)
        self.assertEqual(len(first.aliases), len(set(first.aliases)))

    def test_alias_lookup_finds_a_chipset_with_a_different_normalised_name(self):
        """Alias lookup finds a chipset with a different normalised name."""
        chipset = create_chipset_record(
            vendor="MediaTek",
            name="Helio G99",
            slug="mediatek-helio-g99",
            aliases=["MT6789"],
        )

        resolved = resolve_chipset("MT6789")
        assert resolved is not None
        self.assertEqual(resolved.pk, chipset.pk)
        self.assertEqual(Chipset.objects.count(), 1)

    def test_create_false_never_writes(self):
        """Create false never writes."""
        self.assertIsNone(resolve_chipset("Qualcomm Snapdragon 680", create=False))
        self.assertFalse(Chipset.objects.exists())


class ModelAndVariantReferenceTests(TestCase):
    """Model and variant reference tests."""

    def setUp(self):
        self.brand = Brand.objects.create(name="Chip Brand", slug="chip-brand")

    def test_saving_a_model_resolves_its_chipset_reference(self):
        """Saving a model resolves its chipset reference."""
        model = Model.objects.create(
            brand=self.brand,
            name="Chip Phone",
            slug="chip-phone",
            chipset="Qualcomm Snapdragon 680 (6 nm)",
        )

        model.refresh_from_db()
        chipset = _chipset_of(self, model)
        self.assertEqual(chipset.slug, "qualcomm-snapdragon-680")
        self.assertEqual(list(Model.objects.filter(chipset_ref=chipset)), [model])

    def test_partial_saves_of_the_chipset_text_still_update_the_reference(self):
        """Partial saves of the chipset text still update the reference."""
        model = Model.objects.create(
            brand=self.brand, name="Chip Phone", slug="chip-phone"
        )
        model.chipset = "MediaTek Dimensity 9300"

        model.save(update_fields=["chipset"])

        model.refresh_from_db()
        self.assertEqual(
            _chipset_of(self, model).display_name, "MediaTek Dimensity 9300"
        )

    def test_unrelated_partial_saves_do_not_touch_the_reference(self):
        """Unrelated partial saves do not touch the reference."""
        model = Model.objects.create(
            brand=self.brand,
            name="Chip Phone",
            slug="chip-phone",
            chipset="Unisoc T618",
        )
        before = model.chipset_ref_id

        model.description = "Updated"
        model.save(update_fields=["description"])

        model.refresh_from_db()
        self.assertEqual(model.chipset_ref_id, before)

    def test_a_reference_without_text_fills_the_display_text(self):
        """A reference without text fills the display text."""
        chipset = create_chipset_record(
            vendor="Google", name="Tensor G3", slug="google-tensor-g3"
        )

        model = Model.objects.create(
            brand=self.brand, name="Pixel", slug="pixel", chipset_ref=chipset
        )

        self.assertEqual(model.chipset, "Google Tensor G3")

    def test_variants_resolve_to_the_same_chipset_row(self):
        """Variants resolve to the same chipset row."""
        model = Model.objects.create(
            brand=self.brand,
            name="Chip Phone",
            slug="chip-phone",
            chipset="Qualcomm Snapdragon 680",
        )

        variant = Variant.objects.create(
            model=model, name="Global", slug="global", chipset="Snapdragon 680 4G"
        )

        self.assertEqual(Chipset.objects.filter(vendor__name="Qualcomm").count(), 2)
        variant.refresh_from_db()
        self.assertEqual(_chipset_of(self, variant).vendor.name, "Qualcomm")

    def test_deleting_a_chipset_keeps_the_device_and_its_text(self):
        """Deleting a chipset keeps the device and its text."""
        model = Model.objects.create(
            brand=self.brand,
            name="Chip Phone",
            slug="chip-phone",
            chipset="Unisoc T618",
        )

        _chipset_of(self, model).delete()

        model.refresh_from_db()
        self.assertIsNone(model.chipset_ref)
        self.assertEqual(model.chipset, "Unisoc T618")


class ToolMatchingTests(TestCase):
    """Tool matching tests."""

    def setUp(self):
        self.category = FlashingToolCategory.objects.create(
            name="Matching", slug="matching"
        )
        self.brand = Brand.objects.create(name="Acme", slug="acme")
        self.mediatek = create_chipset_record(
            vendor="MediaTek", name="Helio G99", slug="mediatek-helio-g99"
        )
        self.qualcomm = create_chipset_record(
            vendor="Qualcomm", name="Snapdragon 680", slug="qualcomm-snapdragon-680"
        )
        self.mtk_tool = FlashingTool.objects.create(
            category=self.category, name="MTK Tool", slug="mtk-tool"
        )
        self.mtk_tool.chipsets.add(self.mediatek)
        self.qc_tool = FlashingTool.objects.create(
            category=self.category, name="QC Tool", slug="qc-tool"
        )
        self.qc_tool.chipsets.add(self.qualcomm)

    def _model(self, slug: str, chipset: Chipset | None = None) -> Model:
        return Model.objects.create(
            brand=self.brand, name=slug.title(), slug=slug, chipset_ref=chipset
        )

    def _tool(
        self,
        slug: str,
        *,
        brands: Iterable[Brand] = (),
        chipsets: Iterable[Chipset] = (),
    ) -> FlashingTool:
        tool = FlashingTool.objects.create(
            category=self.category, name=slug.replace("-", " ").title(), slug=slug
        )
        tool.supported_brands.add(*brands)
        tool.chipsets.add(*chipsets)
        return tool

    def test_compatible_tools_follow_the_model_chipset_relation(self):
        """Compatible tools follow the model chipset relation."""
        model = self._model("g99-phone", self.mediatek)

        tools = compatible_tools(self.brand, model)

        self.assertEqual([tool.slug for tool in tools], ["mtk-tool"])

    def test_compatible_tools_keep_brand_and_generic_tools_but_not_other_brands(self):
        """Compatible tools keep brand and generic tools but not other brands."""
        brand_tool = self._tool("acme-usb-tool", brands=[self.brand])
        other_tool = self._tool(
            "other-usb-tool", brands=[Brand.objects.create(name="Other", slug="other")]
        )
        generic = self._tool("adb-and-fastboot")
        model = self._model("sd680-phone", self.qualcomm)

        matched = set(compatible_tools(self.brand, model))

        self.assertEqual(matched, {brand_tool, self.qc_tool, generic})
        self.assertNotIn(other_tool, matched)
        # Public listings leave out generic tools without any brand or chipset limit.
        self.assertEqual(set(tools_for_model(model)), {brand_tool, self.qc_tool})

    def test_an_oem_tool_for_one_vendor_never_reaches_the_brands_other_phones(self):
        """A brand tool limited to MediaTek chips is not offered for Qualcomm phones."""
        oem_mtk = self._tool(
            "acme-mtk-service", brands=[self.brand], chipsets=[self.mediatek]
        )
        qualcomm_model = self._model("sd680-phone", self.qualcomm)
        mediatek_model = self._model("g99-phone", self.mediatek)

        self.assertNotIn(oem_mtk, compatible_tools(self.brand, qualcomm_model))
        self.assertNotIn(oem_mtk, tools_for_model(qualcomm_model))
        self.assertIn(oem_mtk, tools_for_model(mediatek_model))
        self.assertEqual(set(models_for_tool(oem_mtk)), {mediatek_model})
        self.assertIn(oem_mtk, tools_for_chipset_vendor(self.mediatek.vendor))
        self.assertNotIn(oem_mtk, tools_for_chipset_vendor(self.qualcomm.vendor))

    def test_a_model_sold_on_two_vendors_gets_the_tools_of_both(self):
        """A model sold on two vendors gets the tools of both."""
        model = self._model("dual-phone", self.mediatek)
        Variant.objects.create(
            model=model,
            name="Global",
            slug="global",
            model_code="AC-1-G",
            chipset_ref=self.qualcomm,
        )

        self.assertEqual(set(tools_for_model(model)), {self.mtk_tool, self.qc_tool})

    def test_a_model_without_a_known_chipset_gets_no_chipset_tools(self):
        """A model without a known chipset gets no chipset tools."""
        brand_tool = self._tool("acme-usb-tool", brands=[self.brand])
        model = self._model("unknown-phone")

        self.assertEqual(set(compatible_tools(self.brand, model)), {brand_tool})

    def test_chipset_listing_keeps_brand_limited_tools_only_for_brands_using_it(self):
        """Chipset listing keeps brand limited tools only for brands using it."""
        self._model("g99-phone", self.mediatek)
        acme_tool = self._tool(
            "acme-mtk-service", brands=[self.brand], chipsets=[self.mediatek]
        )
        stray_tool = self._tool(
            "other-mtk-service",
            brands=[Brand.objects.create(name="Other", slug="other")],
            chipsets=[self.mediatek],
        )

        listed = set(tools_for_chipset(self.mediatek))

        self.assertEqual(listed, {self.mtk_tool, acme_tool})
        self.assertNotIn(stray_tool, listed)

    def test_a_device_chipset_is_never_guessed_from_its_brand(self):
        """A device chipset is never guessed from its brand."""
        self.assertEqual(resolve_device_chipset("Samsung", "Unknown Phone"), "")
        self.assertEqual(
            resolve_device_chipset("Acer", "Super ZX"), "Qualcomm Snapdragon 680"
        )
