from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("workforce", "0031_nc2_paper_atp_attestation"),
    ]

    operations = [
        migrations.AddField(
            model_name="application",
            name="applicant_e_signature",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="application",
            name="reviewer_e_signature",
            field=models.CharField(blank=True, max_length=255),
        ),
    ]
