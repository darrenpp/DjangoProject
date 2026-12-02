import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("workforce", "0036_nursingidentifiersequence"),
    ]

    operations = [
        migrations.AddField(
            model_name="application",
            name="identity_verification_status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("verified", "Verified"),
                    ("rejected", "Rejected"),
                    ("manual_review", "Manual review"),
                ],
                db_index=True,
                default="pending",
                max_length=30,
            ),
        ),
        migrations.AddField(
            model_name="application",
            name="identity_risk_score",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="application",
            name="identity_risk_snapshot",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="application",
            name="identity_verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="application",
            name="identity_verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="identity_verified_workforce_applications",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
