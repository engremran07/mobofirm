from typing import Any

from django.core.validators import MinLengthValidator
from rest_framework import serializers

from apps.core.drf_typing import ModelSerializerMeta

from .models import (
    MAX_FIRMWARE_FILE_SIZE_BYTES,
    AccessTier,
    Brand,
    BrandCreationRequest,
    ChipsetCreationRequest,
    FirmwarePackageFormat,
    ModelCreationRequest,
    PendingFirmware,
    VariantCreationRequest,
)


class _HierarchyFields(serializers.Serializer):
    """Input-only serializer base: validates a payload and is never saved."""

    def create(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError(f"{type(self).__name__} validates input only; it cannot save.")

    def update(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError(f"{type(self).__name__} validates input only; it cannot save.")

    brand_id = serializers.IntegerField(required=False, allow_null=True)
    model_id = serializers.IntegerField(required=False, allow_null=True)
    variant_id = serializers.IntegerField(required=False, allow_null=True)
    package_format = serializers.ChoiceField(
        choices=FirmwarePackageFormat.choices,
        required=False,
        default=FirmwarePackageFormat.UNKNOWN,
    )
    extra_info = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    access_tier = serializers.ChoiceField(
        choices=AccessTier.choices, required=False, default=AccessTier.FREE
    )
    proposed_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )


class PendingFirmwareUploadSerializer(_HierarchyFields):
    is_password_protected = serializers.BooleanField()
    password = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        validators=[MinLengthValidator(1)],
    )
    file = serializers.FileField()


class ExternalFirmwareSubmitSerializer(_HierarchyFields):
    url = serializers.URLField(max_length=500)
    file_name = serializers.CharField(max_length=255)
    file_size = serializers.IntegerField(
        required=True, min_value=1, max_value=MAX_FIRMWARE_FILE_SIZE_BYTES
    )
    file_hash = serializers.CharField(required=False, allow_blank=True, max_length=64)


class PendingFirmwareSerializer(serializers.ModelSerializer):
    status = serializers.CharField(source="admin_decision", read_only=True)
    extra_info = serializers.SerializerMethodField()

    class Meta(ModelSerializerMeta):
        model = PendingFirmware
        fields = (
            "id",
            "original_file_name",
            "source_type",
            "external_url",
            "file_size",
            "file_hash",
            "uploader",
            "uploaded_brand",
            "uploaded_model",
            "uploaded_variant",
            "package_format",
            "status",
            "extra_info",
            "access_tier",
            "proposed_price",
            "approved_price",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_extra_info(self, obj: PendingFirmware) -> str:
        return str((obj.metadata or {}).get("extra_info", ""))


_REQUEST_READ_ONLY = [
    "id",
    "requested_by",
    "review_suggestion",
    "status",
    "reviewed_by",
    "reviewed_at",
    "notes",
    "created_at",
    "updated_at",
]


class BrandCreationRequestSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = BrandCreationRequest
        fields = (
            "id",
            "name",
            "details",
            "requested_by",
            "review_suggestion",
            "status",
            "reviewed_by",
            "reviewed_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = _REQUEST_READ_ONLY


class ModelCreationRequestSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = ModelCreationRequest
        fields = (
            "id",
            "brand",
            "chipset",
            "name",
            "model_code",
            "details",
            "requested_by",
            "review_suggestion",
            "status",
            "reviewed_by",
            "reviewed_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = _REQUEST_READ_ONLY


class ChipsetCreationRequestSerializer(serializers.ModelSerializer):
    class Meta(ModelSerializerMeta):
        model = ChipsetCreationRequest
        fields = (
            "id",
            "vendor",
            "name",
            "family",
            "aliases",
            "details",
            "requested_by",
            "review_suggestion",
            "status",
            "reviewed_by",
            "reviewed_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = _REQUEST_READ_ONLY


class VariantCreationRequestSerializer(serializers.ModelSerializer):
    brand = serializers.PrimaryKeyRelatedField(
        queryset=Brand.objects.all(),
        write_only=True,
        help_text="Brand of the model; the model must belong to it",
    )

    class Meta(ModelSerializerMeta):
        model = VariantCreationRequest
        fields = (
            "id",
            "brand",
            "model",
            "name",
            "model_code",
            "region",
            "memory",
            "carrier",
            "details",
            "requested_by",
            "review_suggestion",
            "status",
            "reviewed_by",
            "reviewed_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = _REQUEST_READ_ONLY

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["model"].brand_id != attrs["brand"].pk:
            raise serializers.ValidationError(
                {"model": "This model does not belong to the chosen brand."}
            )
        return attrs
