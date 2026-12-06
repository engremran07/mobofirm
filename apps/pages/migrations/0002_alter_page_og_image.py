from typing import ClassVar

from django.db import migrations, models

import apps.pages.models


class Migration(migrations.Migration):
    dependencies: ClassVar[list[tuple[str, str]]] = [("pages", "0001_initial")]

    operations: ClassVar[list[migrations.operations.base.Operation]] = [
        migrations.AlterField(
            model_name="page",
            name="og_image",
            field=models.ImageField(
                blank=True,
                help_text="Open Graph image (2 MiB maximum).",
                null=True,
                upload_to="pages/og/",
                validators=[apps.pages.models.validate_page_image_size],
            ),
        ),
    ]
