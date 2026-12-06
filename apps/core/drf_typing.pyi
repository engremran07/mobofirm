from typing import Any, ClassVar

from rest_framework import serializers

class ModelSerializerMeta(serializers.ModelSerializer.Meta):
    """Typed base for ``ModelSerializer.Meta`` declarations.

    The DRF stubs type ``Meta.model`` with the serializer's own type variable, which
    a nested class cannot bind; this base accepts any model class instead.
    """

    model: ClassVar[type[Any]]
