from typing import ClassVar

from django.db import migrations, models

import apps.firmwares.models


class Migration(migrations.Migration):
    dependencies: ClassVar[list[tuple[str, str]]] = [
        ("firmwares", "0020_anonymize_tracking_identifiers"),
    ]

    operations: ClassVar[list[migrations.operations.base.Operation]] = [
        migrations.AlterField(
            model_name="flashingtool",
            name="hero_image",
            field=models.ImageField(
                blank=True,
                help_text="Tool image (2 MiB maximum).",
                null=True,
                upload_to="flashing_tools/",
                validators=[apps.firmwares.models.validate_catalog_image_size],
            ),
        ),
    ]
