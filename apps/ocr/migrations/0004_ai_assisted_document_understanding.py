from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("ocr", "0003_structured_form_extraction"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="ocrdocument",
            name="ai_pipeline_version",
            field=models.CharField(default="local-ai-ocr-2026.1", max_length=60),
        ),
        migrations.AddField(
            model_name="ocrdocument",
            name="field_confidences",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="ocrdocument",
            name="import_ready",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="ocrdocument",
            name="preprocessing_metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name="ocrdocument",
            name="review_status",
            field=models.CharField(
                choices=[
                    ("new", "Needs Review"),
                    ("reviewed", "Reviewed"),
                    ("corrected", "Reviewed and Corrected"),
                    ("imported", "Imported"),
                    ("rejected", "Rejected"),
                ],
                db_index=True,
                default="new",
                max_length=20,
            ),
        ),
        migrations.CreateModel(
            name="OCRCorrection",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("before_values", models.JSONField(default=dict)),
                ("corrected_values", models.JSONField(default=dict)),
                ("changed_fields", models.JSONField(default=list)),
                ("dataset_version", models.CharField(default="ocr-training-2026.1", max_length=40)),
                ("approved_for_training", models.BooleanField(db_index=True, default=False)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("approved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="approved_ocr_training_examples", to=settings.AUTH_USER_MODEL)),
                ("corrected_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="ocr_corrections", to=settings.AUTH_USER_MODEL)),
                ("ocr_document", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="corrections", to="ocr.ocrdocument")),
            ],
            options={"ordering": ["-created_at", "-pk"]},
        ),
    ]
