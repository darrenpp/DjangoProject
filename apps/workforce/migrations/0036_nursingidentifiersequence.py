from django.db import migrations, models


def seed_nursing_identifier_sequences(apps, schema_editor):
    NursingIdentifierSequence = apps.get_model("workforce", "NursingIdentifierSequence")
    seeds = [
        {
            "sequence_type": "registration",
            "prefix": "GD",
            "next_number": 68920,
            "is_active": True,
            "notes": "Seeded from configured database scan: last manual GD registration was GD 68919.",
        },
        {
            "sequence_type": "registration",
            "prefix": "PG",
            "next_number": 44613,
            "is_active": False,
            "notes": "Inactive pending Council confirmation: operational max PG 9113, analytics max PG 44612.",
        },
        {
            "sequence_type": "registration",
            "prefix": "DGN",
            "next_number": 1,
            "is_active": False,
            "notes": "Inactive until the Council confirms the last manual DGN number.",
        },
        {
            "sequence_type": "registration",
            "prefix": "BGN",
            "next_number": 1,
            "is_active": False,
            "notes": "Inactive until the Council confirms the last manual BGN number.",
        },
        {
            "sequence_type": "practitioner",
            "prefix": "PN",
            "next_number": 1,
            "is_active": True,
            "notes": "New controlled Nursing Council practitioner-number sequence for full-licence approval.",
        },
    ]
    for seed in seeds:
        NursingIdentifierSequence.objects.update_or_create(
            sequence_type=seed["sequence_type"],
            prefix=seed["prefix"],
            defaults={
                "next_number": seed["next_number"],
                "is_active": seed["is_active"],
                "notes": seed["notes"],
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ("workforce", "0035_practicinglicenserecord_specialty"),
    ]

    operations = [
        migrations.CreateModel(
            name="NursingIdentifierSequence",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("sequence_type", models.CharField(choices=[("registration", "Registration number"), ("practitioner", "Practitioner number")], max_length=30)),
                ("prefix", models.CharField(max_length=20)),
                ("next_number", models.PositiveIntegerField(default=1)),
                ("is_active", models.BooleanField(default=True)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.AlterUniqueTogether(
            name="nursingidentifiersequence",
            unique_together={("sequence_type", "prefix")},
        ),
        migrations.AddIndex(
            model_name="nursingidentifiersequence",
            index=models.Index(fields=["sequence_type", "prefix", "is_active"], name="workforce_nu_sequen_9254a9_idx"),
        ),
        migrations.RunPython(seed_nursing_identifier_sequences, migrations.RunPython.noop),
    ]
