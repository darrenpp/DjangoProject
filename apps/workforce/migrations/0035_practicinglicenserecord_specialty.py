from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("workforce", "0034_atplicencecollectionregister"),
    ]

    operations = [
        migrations.AddField(
            model_name="practicinglicenserecord",
            name="specialty",
            field=models.CharField(
                blank=True,
                help_text="Recognised specialty recorded after the practitioner receives it.",
                max_length=255,
            ),
        ),
    ]
