import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def populate_verification_tokens(apps, schema_editor):
    Application = apps.get_model("workforce", "Application")
    for application in Application.objects.filter(verification_token__isnull=True).iterator():
        application.verification_token = uuid.uuid4()
        application.save(update_fields=["verification_token"])


class Migration(migrations.Migration):

    dependencies = [
        ("workforce", "0030_clinicalprivilege_credentialverification_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ATPNumberSequence",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("year", models.PositiveIntegerField(unique=True)),
                ("next_number", models.PositiveIntegerField(default=1)),
            ],
        ),
        migrations.AddField(
            model_name="application",
            name="applicant_attested_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="application",
            name="atp_number",
            field=models.CharField(blank=True, db_index=True, max_length=30, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="application",
            name="paper_application",
            field=models.FileField(blank=True, null=True, upload_to="applications/nursing/full_licence/%Y/%m/"),
        ),
        migrations.AddField(
            model_name="application",
            name="reviewer_attested_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="application",
            name="submitted_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="submitted_workforce_applications",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="application",
            name="verification_token",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.RunPython(populate_verification_tokens, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="application",
            name="verification_token",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]
