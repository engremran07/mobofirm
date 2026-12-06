from typing import ClassVar

from django.db import migrations, models

import apps.users.profile_models


class Migration(migrations.Migration):
    dependencies: ClassVar[list[tuple[str, str]]] = [("users", "0008_account_erasure")]

    operations: ClassVar[list[migrations.operations.base.Operation]] = [
        migrations.AlterField(
            model_name="profile",
            name="avatar",
            field=models.ImageField(
                blank=True,
                help_text="Profile image (2 MiB maximum).",
                null=True,
                upload_to="profiles/avatars/",
                validators=[apps.users.profile_models.validate_profile_image_size],
            ),
        ),
        migrations.AlterField(
            model_name="profile",
            name="cover",
            field=models.ImageField(
                blank=True,
                help_text="Profile cover image (2 MiB maximum).",
                null=True,
                upload_to="profiles/covers/",
                validators=[apps.users.profile_models.validate_profile_image_size],
            ),
        ),
    ]
