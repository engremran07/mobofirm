"""Type-checking support for Django REST framework model serializers.

Type checkers read ``drf_typing.pyi``, which derives ``ModelSerializerMeta`` from the
``ModelSerializer.Meta`` that only DRF's stubs declare. DRF defines no such class at
runtime, where serializers read plain ``Meta`` options from this empty base.
"""


class ModelSerializerMeta:
    """Base of ``ModelSerializer.Meta`` declarations; DRF reads their options."""
