"""End-user catalogue requests: required parents, dedupe, approval and admin create flows."""

from __future__ import annotations

import pytest
from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory
from django.urls import reverse
from rest_framework.test import APIClient

from apps.firmwares import catalog_requests as service
from apps.firmwares.chipsets import create_chipset_record
from apps.firmwares.models import (
    Brand,
    BrandCreationRequest,
    Chipset,
    ChipsetCreationRequest,
    Model,
    ModelCreationRequest,
    OfficialFirmware,
    Variant,
    VariantCreationRequest,
)
from apps.firmwares.tracking_models import FirmwareRequest, FirmwareRequestSupport
from apps.firmwares.variant_rules import VariantIdentity


def client_for(user):
    """Return client for."""
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture(name="chipset")
def chipset_fixture():
    """Provide chipset."""
    return create_chipset_record(
        vendor="MediaTek", name="Helio G99", slug="mediatek-helio-g99"
    )


@pytest.fixture(name="reviewer")
def reviewer_fixture(make_user):
    """Provide reviewer."""
    return make_user("catalog-reviewer", superuser=True)


# --------------------------------------------------------------------------- pages


@pytest.mark.django_db
class TestRequestPages:
    """Request pages tests."""

    def test_anonymous_visitors_are_sent_to_sign_in(self):
        """Anonymous visitors are sent to sign in."""
        response = Client().get(reverse("firmwares:request_model"))

        assert response.status_code == 302
        assert "/login" in response["Location"]

    def test_unverified_users_cannot_submit(self, make_user, catalog):
        """Unverified users cannot submit."""
        user = make_user("unverified", verified=False)

        response = client_for(user).post(
            reverse("firmwares:request_model"),
            {"brand": catalog.brand.pk, "name": "Ghost One"},
        )

        assert response.status_code == 302
        assert not ModelCreationRequest.objects.exists()

    def test_a_model_request_requires_the_brand(self, make_user):
        """A model request requires the brand."""
        user = make_user("no-brand")

        response = client_for(user).post(
            reverse("firmwares:request_model"), {"name": "Orphan Model"}
        )

        assert response.status_code == 200
        assert "Choose the brand from the list." in response.content.decode()
        assert not ModelCreationRequest.objects.exists()

    def test_a_model_request_keeps_the_brand_and_the_optional_chipset(
        self, make_user, catalog, chipset
    ):
        """A model request keeps the brand and the optional chipset."""
        user = make_user("model-requester")

        response = client_for(user).post(
            reverse("firmwares:request_model"),
            {
                "brand": catalog.brand.pk,
                "chipset": chipset.pk,
                "name": "Phone Two",
                "model_code": "AC-2",
            },
        )

        assert response.status_code == 302
        pending = ModelCreationRequest.objects.get()
        assert (pending.brand, pending.chipset, pending.requested_by) == (
            catalog.brand,
            chipset,
            user,
        )

    def test_the_chipset_is_optional(self, make_user, catalog):
        """The chipset is optional."""
        response = client_for(make_user("no-chipset")).post(
            reverse("firmwares:request_model"),
            {"brand": catalog.brand.pk, "name": "Plain Phone"},
        )

        assert response.status_code == 302
        assert ModelCreationRequest.objects.get().chipset is None

    def test_same_model_name_can_be_requested_for_another_chipset(
        self, make_user, catalog, chipset
    ):
        """Same model name can be requested for another chipset."""
        other_chipset = create_chipset_record(
            vendor="Qualcomm",
            name="Snapdragon 8 Gen 3",
            slug="qualcomm-snapdragon-8-gen-3",
        )
        Model.objects.create(
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            slug="sm-s928b",
            chipset_ref=chipset,
        )

        pending = service.submit_model_request(
            make_user("second-chipset-model"),
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            model_code="SM-S928U",
            chipset=other_chipset,
        )

        assert pending.chipset == other_chipset
        assert pending.model_code == "SM-S928U"

    def test_same_model_name_and_chipset_are_still_duplicates(
        self, make_user, catalog, chipset
    ):
        """Same model name and chipset are still duplicates."""
        Model.objects.create(
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            slug="sm-s928b",
            chipset_ref=chipset,
        )

        with pytest.raises(service.CatalogRequestError, match="already exists"):
            service.submit_model_request(
                make_user("same-chipset-model"),
                brand=catalog.brand,
                name="Galaxy S24 Ultra",
                chipset=chipset,
            )

    def test_pending_model_requests_are_unique_per_chipset(
        self, make_user, catalog, chipset
    ):
        """Pending model requests are unique per chipset."""
        other_chipset = create_chipset_record(
            vendor="Qualcomm",
            name="Snapdragon 8 Gen 3",
            slug="qualcomm-snapdragon-8-gen-3",
        )
        service.submit_model_request(
            make_user("exynos-request"),
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            chipset=chipset,
        )
        service.submit_model_request(
            make_user("snapdragon-request"),
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            chipset=other_chipset,
        )

        with pytest.raises(service.CatalogRequestError, match="already waiting"):
            service.submit_model_request(
                make_user("duplicate-exynos-request"),
                brand=catalog.brand,
                name="Galaxy S24 Ultra",
                chipset=chipset,
            )

        assert (
            ModelCreationRequest.objects.filter(
                brand=catalog.brand, name="Galaxy S24 Ultra"
            ).count()
            == 2
        )

    def test_database_request_constraint_uses_chipset_identity(
        self, make_user, catalog, chipset
    ):
        """Database request constraint uses chipset identity."""
        other_chipset = create_chipset_record(
            vendor="Qualcomm",
            name="Snapdragon 8 Gen 3",
            slug="qualcomm-snapdragon-8-gen-3",
        )
        requester = make_user("db-model-request")
        ModelCreationRequest.objects.create(
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            chipset=chipset,
            requested_by=requester,
        )
        ModelCreationRequest.objects.create(
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            chipset=other_chipset,
            requested_by=requester,
        )

        with pytest.raises(IntegrityError), transaction.atomic():
            ModelCreationRequest.objects.create(
                brand=catalog.brand,
                name="galaxy s24 ultra",
                chipset=chipset,
                requested_by=requester,
            )

    def test_a_variant_request_requires_brand_and_model(self, make_user, catalog):
        """A variant request requires brand and model."""
        client = client_for(make_user("variant-requester"))
        url = reverse("firmwares:request_variant")

        no_model = client.post(url, {"brand": catalog.brand.pk, "name": "India"})
        no_brand = client.post(url, {"model": catalog.model.pk, "name": "India"})

        assert "Choose the model from the list." in no_model.content.decode()
        assert "Choose the brand from the list." in no_brand.content.decode()
        assert not VariantCreationRequest.objects.exists()

    def test_a_variant_request_rejects_a_model_of_another_brand(
        self, make_user, catalog
    ):
        """A variant request rejects a model of another brand."""
        other = Brand.objects.create(name="Other", slug="other")

        response = client_for(make_user("mismatch")).post(
            reverse("firmwares:request_variant"),
            {"brand": other.pk, "model": catalog.model.pk, "name": "India"},
        )

        assert "does not belong to the chosen brand" in response.content.decode()
        assert not VariantCreationRequest.objects.exists()

    def test_a_valid_variant_request_is_stored_against_the_model(
        self, make_user, catalog
    ):
        """A valid variant request is stored against the model."""
        response = client_for(make_user("variant-ok")).post(
            reverse("firmwares:request_variant"),
            {
                "brand": catalog.brand.pk,
                "model": catalog.model.pk,
                "name": "India",
                "region": "IN",
            },
        )

        assert response.status_code == 302
        assert VariantCreationRequest.objects.get().model == catalog.model

    def test_existing_entries_are_refused_with_a_hint(self, make_user, catalog):
        """Existing entries are refused with a hint."""
        response = client_for(make_user("dupe")).post(
            reverse("firmwares:request_model"),
            {"brand": catalog.brand.pk, "name": "Phone One"},
        )

        assert response.status_code == 200
        assert "already exists in the catalogue" in response.content.decode()
        assert not ModelCreationRequest.objects.exists()

    def test_the_live_check_reports_existing_models_of_the_brand(
        self, make_user, catalog
    ):
        """The live check reports existing models of the brand."""
        response = client_for(make_user("check")).get(
            reverse("firmwares:request_check"),
            {"kind": "model", "name": "Phone One", "brand": catalog.brand.pk},
        )

        assert response.status_code == 200
        assert "already exists" in response.content.decode()

    def test_the_live_check_scopes_existing_models_to_the_selected_chipset(
        self, make_user, catalog, chipset
    ):
        """The live check scopes existing models to the selected chipset."""
        other_chipset = create_chipset_record(
            vendor="Qualcomm",
            name="Snapdragon 8 Gen 3",
            slug="qualcomm-snapdragon-8-gen-3",
        )
        Model.objects.create(
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            slug="sm-s928b",
            chipset_ref=chipset,
        )

        response = client_for(make_user("chipset-live-check")).get(
            reverse("firmwares:request_check"),
            {
                "kind": "model",
                "name": "Galaxy S24 Ultra",
                "brand": catalog.brand.pk,
                "chipset": other_chipset.pk,
            },
        )

        assert response.status_code == 200
        assert "already exists" not in response.content.decode()

    def test_my_requests_lists_status_and_reviewer_reason(
        self, make_user, catalog, reviewer
    ):
        """My requests lists status and reviewer reason."""
        user = make_user("lister")
        pending = service.submit_model_request(
            user, brand=catalog.brand, name="Listed Phone"
        )
        service.reject_catalog_request(pending, reviewer, reason="Not a real device")

        page = client_for(user).get(reverse("firmwares:my_requests"))

        body = page.content.decode()
        assert "Listed Phone" in body
        assert "Not a real device" in body

    def test_signed_out_empty_states_offer_a_request_link(self):
        """Signed out empty states offer a request link."""
        response = Client().get(reverse("firmwares:brand_list"), {"q": "zzzz"})

        assert 'data-request-cta="brand"' in response.content.decode()


# --------------------------------------------------------------------------- services


@pytest.mark.django_db
class TestApproval:
    """Approval tests."""

    def test_approving_a_model_request_uses_the_requested_brand_and_chipset(
        self, make_user, catalog, chipset, reviewer
    ):
        """Approving a model request uses the requested brand and chipset."""
        pending = service.submit_model_request(
            make_user("approved-model"),
            brand=catalog.brand,
            name="Phone Three",
            chipset=chipset,
        )

        model, created = service.approve_model_request(pending, reviewer)

        assert created
        assert (model.brand, model.chipset_ref) == (catalog.brand, chipset)
        assert model.chipset == chipset.display_name
        pending.refresh_from_db()
        assert pending.status == "approved"
        assert pending.reviewed_by == reviewer
        firmware_request = FirmwareRequest.objects.get(
            brand=catalog.brand, model=model, firmware_type="official"
        )
        assert (firmware_request.status, firmware_request.request_count) == (
            "open",
            1,
        )
        assert firmware_request.urgency == 2
        assert FirmwareRequestSupport.objects.filter(
            request=firmware_request, user=pending.requested_by
        ).exists()

    def test_approving_a_model_joins_existing_official_firmware_demand(
        self, make_user, catalog, reviewer
    ):
        """Approving a model joins existing official firmware demand."""
        existing_model = Model.objects.create(
            brand=catalog.brand, name="Phone Three", slug="phone-three"
        )
        first_requester = make_user("first-model-requester")
        firmware_request = FirmwareRequest.objects.create(
            brand=catalog.brand,
            model=existing_model,
            firmware_type="official",
            requested_by=first_requester,
            request_count=1,
        )
        FirmwareRequestSupport.objects.create(
            request=firmware_request, user=first_requester
        )
        second_requester = make_user("second-model-requester")
        pending = service.submit_model_request(
            second_requester, brand=catalog.brand, name="Phone Three Candidate"
        )

        model, created = service.approve_model_request(
            pending,
            reviewer,
            overrides=service.Overrides(
                name=existing_model.name, slug=existing_model.slug
            ),
        )

        assert model == existing_model
        assert not created
        firmware_request.refresh_from_db()
        assert firmware_request.request_count == 2
        assert (
            FirmwareRequest.objects.filter(
                brand=catalog.brand, model=existing_model, firmware_type="official"
            ).count()
            == 1
        )
        assert FirmwareRequestSupport.objects.filter(
            request=firmware_request, user=second_requester
        ).exists()

    def test_approving_a_model_does_not_request_existing_approved_official_firmware(
        self, make_user, catalog, reviewer
    ):
        """Approving a model does not request existing approved official firmware."""
        pending = service.submit_model_request(
            make_user("firmware-already-published"),
            brand=catalog.brand,
            name="Phone Candidate",
        )
        OfficialFirmware.objects.create(
            brand=catalog.brand,
            model=catalog.model,
            original_file_name="existing.zip",
            stored_file_path="/firmware/existing.zip",
            is_active=True,
            is_verified=True,
        )

        model, created = service.approve_model_request(
            pending,
            reviewer,
            overrides=service.Overrides(
                name=catalog.model.name, slug=catalog.model.slug
            ),
        )

        assert model == catalog.model
        assert not created
        assert not FirmwareRequest.objects.filter(
            brand=catalog.brand, model=model, firmware_type="official"
        ).exists()

    def test_approving_a_model_rolls_back_when_its_firmware_demand_is_closed(
        self, make_user, catalog, reviewer
    ):
        """Approving a model rolls back when its firmware demand is closed."""
        FirmwareRequest.objects.create(
            brand=catalog.brand,
            model=catalog.model,
            firmware_type="official",
            status="rejected",
        )
        pending = service.submit_model_request(
            make_user("closed-firmware-demand"),
            brand=catalog.brand,
            name="Phone Candidate",
        )

        with pytest.raises(ValidationError, match="closed Official firmware request"):
            service.approve_model_request(
                pending,
                reviewer,
                overrides=service.Overrides(
                    name=catalog.model.name, slug=catalog.model.slug
                ),
            )

        pending.refresh_from_db()
        assert pending.status == "pending"
        assert not Model.objects.filter(
            brand=catalog.brand, slug="phone-candidate"
        ).exists()

    def test_approving_model_request_rejects_an_existing_active_model_code(
        self, make_user, catalog, reviewer
    ):
        """Approving model request rejects an existing active model code."""
        Model.objects.create(
            brand=catalog.brand,
            name="Existing Phone",
            slug="existing-phone",
            model_code="SM-LOCKED",
        )
        pending = service.submit_model_request(
            make_user("duplicate-model-code"),
            brand=catalog.brand,
            name="New Phone",
            model_code="sm-locked",
        )

        with pytest.raises(ValidationError, match="already assigned"):
            service.approve_model_request(pending, reviewer)

        pending.refresh_from_db()
        assert pending.status == "pending"
        assert not Model.objects.filter(brand=catalog.brand, slug="sm-locked").exists()

    def test_approving_variant_request_rejects_a_code_owned_by_another_model(
        self, make_user, catalog, reviewer
    ):
        """Approving variant request rejects a code owned by another model."""
        Model.objects.create(
            brand=catalog.brand,
            name="Other Phone",
            slug="other-phone",
            model_code="SM-LOCKED",
        )
        pending = service.submit_variant_request(
            make_user("duplicate-variant-code"),
            model=catalog.model,
            identity=VariantIdentity(model_code="sm-locked"),
        )

        with pytest.raises(ValidationError, match="already assigned"):
            service.approve_variant_request(pending, reviewer)

        pending.refresh_from_db()
        assert pending.status == "pending"
        assert not Variant.objects.filter(
            model=catalog.model, model_code="SM-LOCKED"
        ).exists()

    def test_approving_same_name_with_another_chipset_creates_a_sibling(
        self, make_user, catalog, chipset, reviewer
    ):
        """Approving same name with another chipset creates a sibling."""
        other_chipset = create_chipset_record(
            vendor="Qualcomm",
            name="Snapdragon 8 Gen 3",
            slug="qualcomm-snapdragon-8-gen-3",
        )
        Model.objects.create(
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            slug="sm-s928b",
            model_code="SM-S928B",
            chipset_ref=chipset,
        )
        pending = service.submit_model_request(
            make_user("approved-sibling-model"),
            brand=catalog.brand,
            name="Galaxy S24 Ultra",
            model_code="sm-s928u",
            chipset=other_chipset,
        )

        sibling, created = service.approve_model_request(pending, reviewer)

        assert created
        assert (
            sibling.name,
            sibling.chipset_ref,
            sibling.model_code,
            sibling.slug,
        ) == (
            "Galaxy S24 Ultra",
            other_chipset,
            "SM-S928U",
            "sm-s928u",
        )
        assert (
            Model.objects.filter(brand=catalog.brand, name="Galaxy S24 Ultra").count()
            == 2
        )

    def test_approving_a_variant_request_creates_it_under_the_requested_model(
        self, make_user, catalog, reviewer
    ):
        """Approving a variant request creates it under the requested model."""
        pending = service.submit_variant_request(
            make_user("approved-variant"),
            model=catalog.model,
            name="EU",
            identity=VariantIdentity(region="EU"),
        )

        variant, created = service.approve_variant_request(pending, reviewer)

        assert created
        assert variant.model == catalog.model
        assert variant.region == "EU"

    def test_a_decision_can_only_be_made_once(self, make_user, catalog, reviewer):
        """A decision can only be made once."""
        pending = service.submit_model_request(
            make_user("twice"), brand=catalog.brand, name="Once Only"
        )
        service.approve_model_request(pending, reviewer)

        with pytest.raises(ValidationError):
            service.approve_model_request(pending, reviewer)

        assert Model.objects.filter(brand=catalog.brand, name="Once Only").count() == 1

    def test_only_reviewers_may_decide(self, make_user, catalog):
        """Only reviewers may decide."""
        pending = service.submit_model_request(
            make_user("owner"), brand=catalog.brand, name="Guarded"
        )

        with pytest.raises(PermissionDenied):
            service.approve_model_request(pending, make_user("plain-user"))

        pending.refresh_from_db()
        assert pending.status == "pending"

    def test_rejection_needs_a_reason(self, make_user, catalog, reviewer):
        """Rejection needs a reason."""
        pending = service.submit_model_request(
            make_user("rejected"), brand=catalog.brand, name="Nope"
        )

        with pytest.raises(ValidationError):
            service.reject_catalog_request(pending, reviewer, reason=" ")

        service.reject_catalog_request(pending, reviewer, reason="Duplicate")
        pending.refresh_from_db()
        assert (pending.status, pending.notes) == ("rejected", "Duplicate")

    def test_a_chipset_request_creates_the_chipset(self, make_user, reviewer):
        """A chipset request creates the chipset."""
        pending = service.submit_chipset_request(
            make_user("chipset-user"),
            vendor="Unisoc",
            name="T820",
            aliases="UNISOC T820, T-820",
        )

        created, _ = service.approve_chipset_request(pending, reviewer)

        assert Chipset.objects.get(pk=created.pk).aliases == [
            "UNISOC T820",
            "T-820",
        ]

    def test_requests_are_rate_limited(self, make_user, catalog, settings):
        """Requests are rate limited."""
        settings.FIRMWARE_REQUESTS_PER_HOUR = 1
        user = make_user("spammer")
        service.submit_model_request(user, brand=catalog.brand, name="First Phone")

        with pytest.raises(service.RequestRateLimited):
            service.submit_model_request(user, brand=catalog.brand, name="Second Phone")

    def test_a_pending_duplicate_is_refused(self, make_user, catalog):
        """A pending duplicate is refused."""
        service.submit_model_request(
            make_user("first"), brand=catalog.brand, name="Same Phone"
        )

        with pytest.raises(service.CatalogRequestError):
            service.submit_model_request(
                make_user("second"), brand=catalog.brand, name="same phone"
            )


# --------------------------------------------------------------------------- REST


@pytest.mark.django_db
class TestRequestApi:
    """Request API tests."""

    def test_the_variant_request_requires_a_brand_matching_the_model(
        self, make_user, catalog
    ):
        """The variant request requires a brand matching the model."""
        api = APIClient()
        api.force_authenticate(make_user("api-variant"))
        other = Brand.objects.create(name="Other", slug="other")
        url = reverse("firmwares:variant-requests-list")

        missing = api.post(
            url, {"model": catalog.model.pk, "name": "India"}, format="json"
        )
        mismatch = api.post(
            url,
            {"brand": other.pk, "model": catalog.model.pk, "name": "India"},
            format="json",
        )
        valid = api.post(
            url,
            {
                "brand": catalog.brand.pk,
                "model": catalog.model.pk,
                "name": "India",
                "region": "IN",
            },
            format="json",
        )
        no_identity = api.post(
            url,
            {"brand": catalog.brand.pk, "model": catalog.model.pk, "name": "Other"},
            format="json",
        )

        assert missing.status_code == 400
        assert mismatch.status_code == 400
        assert no_identity.status_code == 400
        assert valid.status_code == 201, valid.content

    def test_the_model_request_accepts_an_optional_chipset(
        self, make_user, catalog, chipset
    ):
        """The model request accepts an optional chipset."""
        api = APIClient()
        api.force_authenticate(make_user("api-model"))

        response = api.post(
            reverse("firmwares:model-requests-list"),
            {"brand": catalog.brand.pk, "chipset": chipset.pk, "name": "Api Phone"},
            format="json",
        )

        assert response.status_code == 201, response.content
        assert ModelCreationRequest.objects.get().chipset == chipset

    def test_staff_approve_through_the_same_service(self, make_user, catalog, reviewer):
        """Staff approve through the same service."""
        pending = service.submit_model_request(
            make_user("api-owner"), brand=catalog.brand, name="Api Approved"
        )
        api = APIClient()
        api.force_authenticate(reviewer)

        response = api.post(
            reverse("firmwares:model-requests-approve", args=[pending.pk]),
            {"reason": "ok"},
            format="json",
        )

        assert response.status_code == 200
        assert Model.objects.filter(brand=catalog.brand, name="Api Approved").exists()


# --------------------------------------------------------------------------- admin


@pytest.mark.django_db
class TestAdminCreateFlows:
    """Admin create flows tests."""

    def test_request_queues_have_no_add_permission(self, reviewer):
        """Request queues have no add permission."""
        request = RequestFactory().get("/")
        request.user = reviewer

        for model in (
            BrandCreationRequest,
            ModelCreationRequest,
            VariantCreationRequest,
            ChipsetCreationRequest,
        ):
            assert not admin.site.get_model_admin(model).has_add_permission(request)

    def test_the_variant_form_needs_a_brand_and_a_model_of_that_brand(
        self, reviewer, catalog
    ):
        """The variant form needs a brand and a model of that brand."""
        other = Brand.objects.create(name="Other", slug="other")
        client = client_for(reviewer)
        url = reverse("admin:firmwares_variant_add")
        data = {"name": "Admin Variant", "slug": "admin-variant", "is_active": "on"}

        no_brand = client.post(url, {**data, "model": catalog.model.pk})
        wrong = client.post(url, {**data, "brand": other.pk, "model": catalog.model.pk})
        valid = client.post(
            url, {**data, "brand": catalog.brand.pk, "model": catalog.model.pk}
        )

        assert no_brand.status_code == 200
        assert wrong.status_code == 200
        assert valid.status_code == 302, valid.content.decode()[:2000]
        assert Variant.objects.filter(slug="admin-variant").count() == 1

    def test_the_variant_form_offers_only_the_chosen_brands_models(
        self, reviewer, catalog
    ):
        """The variant form offers only the chosen brands models."""
        other = Brand.objects.create(name="Other", slug="other")
        Model.objects.create(brand=other, name="Foreign Phone", slug="foreign")
        client = client_for(reviewer)

        options = client.get(
            reverse("admin:firmwares_variant_model_options"),
            {"brand": catalog.brand.pk},
        ).content.decode()
        nothing = client.get(
            reverse("admin:firmwares_variant_model_options"), {"brand": ""}
        ).content.decode()
        form = client.get(reverse("admin:firmwares_variant_add")).content.decode()

        assert "Phone One" in options
        assert "Foreign Phone" not in options
        assert "Phone One" not in nothing
        assert "model-options" in form

    def test_the_model_add_form_requires_a_brand_and_keeps_the_chipset_optional(
        self, reviewer, chipset
    ):
        """The model add form requires a brand and keeps the chipset optional."""
        client = client_for(reviewer)
        url = reverse("admin:firmwares_model_add")
        data = {
            "name": "Admin Phone",
            "slug": "admin-phone",
            "status": "available",
            "variants-TOTAL_FORMS": 0,
            "variants-INITIAL_FORMS": 0,
            "variants-MIN_NUM_FORMS": 0,
            "variants-MAX_NUM_FORMS": 1000,
        }

        without_brand = client.post(url, data)
        with_both = client.post(
            url,
            {
                **data,
                "brand": Brand.objects.create(name="B", slug="b").pk,
                "chipset_ref": chipset.pk,
            },
        )

        assert without_brand.status_code == 200
        assert with_both.status_code == 302, (
            with_both.context["adminform"].form.errors
            or with_both.context["inline_admin_formsets"][0].formset.errors
        )
        assert Model.objects.get(slug="admin-phone").chipset_ref == chipset
