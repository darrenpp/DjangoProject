from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.dashboard.models import (
    NursingAnalyticsSnapshot,
    NursingCadreStageMetric,
    NursingFacilityCadreYearMetric,
    NursingInstitutionCadreYearMetric,
    NursingLifecycleFact,
)
from apps.workforce.models import (
    AuditLog,
    Cadre,
    CommunityHealthWorker,
    CredentialVerification,
    DataImportBatch,
    Facility,
    FacilityAccreditation,
    PracticingLicenseRecord,
    Qualification,
    TrainingInstitution,
)
from apps.workforce.services.reference_normalization import (
    canonical_cadre_label,
    canonical_facility_label,
    canonical_institution_label,
)


class ReferenceLabelNormalizationTests(TestCase):
    def setUp(self):
        self.batch = DataImportBatch.objects.create(
            source_file_name="reference-normalization-test.xlsx",
            source_kind="nursing_license_workbook",
            status="completed",
        )
        self.canonical_cadre = Cadre.objects.create(name="Community Health Worker", category="chw")
        self.alias_cadre = Cadre.objects.create(name="Community Health Worker (CHW)", category="nursing")
        self.worker = CommunityHealthWorker.objects.create(
            first_name="Alias",
            last_name="Cadre",
            cadre=self.alias_cadre,
        )

        self.institution = TrainingInstitution.objects.create(name="Mt. Ambra", type="CHW Training School")
        self.institution_alias = TrainingInstitution.objects.create(name="Mt. Amba", type="CHW Training School")
        self.qualification = Qualification.objects.create(
            qualification_name="CHW certificate",
            institution=self.institution_alias,
            institution_name="Mt. Amba",
        )
        self.credential = CredentialVerification.objects.create(
            credential_title="CHW certificate",
            issuing_institution="Mt. Amba",
        )

        self.facility = Facility.objects.create(
            name="Port Moresby General Hospital",
            type="hospital",
            ownership="public",
        )
        self.facility_alias = Facility.objects.create(
            name="Portmoresby General Hospital",
            type="hospital",
            ownership="public",
        )
        self.accreditation = FacilityAccreditation.objects.create(facility=self.facility_alias)

        # Use bulk_create to emulate historic import rows created before the
        # model-level normalizer was introduced.
        PracticingLicenseRecord.objects.bulk_create([
            PracticingLicenseRecord(
                batch=self.batch,
                source_sheet_name="Legacy",
                source_row=1,
                record_type="practicing_license",
                target_model="nursingprofessional",
                full_name="Legacy Record",
                category="Genearal Nurse",
                institution_name="Lae SON",
                workplace_address="Portmoresby General Hospital",
                province="National Capital District",
            ),
        ])
        self.imported_record = PracticingLicenseRecord.objects.get(source_row=1)

        self.snapshot = NursingAnalyticsSnapshot.objects.create(
            source_file_name="reference-normalization-dashboard.xlsx",
            source_file_hash="a" * 64,
        )
        NursingLifecycleFact.objects.create(
            snapshot=self.snapshot,
            record_id="reference-label-1",
            lifecycle_stage="Authority to Practice",
            cadre="Community Health Worker (CHW)",
            institution="Atoifi Adventist Con",
            facility="Portmoresby General Hospital",
            province="National Capital District",
            organization_type="Hospital",
        )
        NursingCadreStageMetric.objects.create(
            snapshot=self.snapshot,
            cadre="Community Health Worker (CHW)",
            cadre_group="Nursing",
            authority_to_practice_count=1,
            grand_total=1,
        )
        NursingFacilityCadreYearMetric.objects.create(
            snapshot=self.snapshot,
            facility="Portmoresby General Hospital",
            province="National Capital District",
            organization_type="Hospital",
            cadre="Community Health Worker (CHW)",
            year=2026,
            year_label="2026",
            count=1,
        )
        NursingInstitutionCadreYearMetric.objects.create(
            snapshot=self.snapshot,
            institution="Atoifi Adventist Con",
            lifecycle_stage="Authority to Practice",
            cadre="Community Health Worker (CHW)",
            year=2026,
            year_label="2026",
            count=1,
        )

    def test_known_rules_are_conservative(self):
        self.assertEqual(canonical_cadre_label("Genearal Nurse"), "General Nurse")
        self.assertEqual(canonical_facility_label("Portmoresby General Hospital"), "Port Moresby General Hospital")
        self.assertEqual(canonical_institution_label("Lae SON", scope="nursing"), "Lae School of Nursing")
        self.assertEqual(canonical_institution_label("Mendi School of Nursng", scope="nursing"), "Mendi School of Nursng")

    def test_new_import_records_are_normalized_and_keep_audit_source(self):
        record = PracticingLicenseRecord.objects.create(
            batch=self.batch,
            source_sheet_name="Future import",
            source_row=99,
            record_type="practicing_license",
            target_model="nursingprofessional",
            full_name="Future Record",
            category="Genearal Nurse",
            institution_name="Lae SON",
            workplace_address="Portmoresby General Hospital",
            raw_payload={"source": "test"},
        )
        self.assertEqual(record.category, "General Nurse")
        self.assertEqual(record.institution_name, "Lae School of Nursing")
        self.assertEqual(record.workplace_address, "Port Moresby General Hospital")
        self.assertEqual(
            record.raw_payload["_reference_label_normalization"]["category"]["source"],
            "Genearal Nurse",
        )

    def test_dry_run_then_apply_merges_and_normalizes_display_sources(self):
        dry_run_output = StringIO()
        call_command("normalize_reference_labels", stdout=dry_run_output)
        self.assertTrue(Cadre.objects.filter(pk=self.alias_cadre.pk).exists())
        self.imported_record.refresh_from_db()
        self.assertEqual(self.imported_record.category, "Genearal Nurse")

        output = StringIO()
        call_command("normalize_reference_labels", "--apply", stdout=output)

        self.worker.refresh_from_db()
        self.assertEqual(self.worker.cadre_id, self.canonical_cadre.pk)
        self.assertFalse(Cadre.objects.filter(pk=self.alias_cadre.pk).exists())

        self.qualification.refresh_from_db()
        self.credential.refresh_from_db()
        self.assertEqual(self.qualification.institution_id, self.institution.pk)
        self.assertEqual(self.qualification.institution_name, "Mt. Ambra")
        self.assertEqual(self.credential.issuing_institution, "Mt. Ambra")
        self.assertFalse(TrainingInstitution.objects.filter(pk=self.institution_alias.pk).exists())

        self.accreditation.refresh_from_db()
        self.assertEqual(self.accreditation.facility_id, self.facility.pk)
        self.assertFalse(Facility.objects.filter(pk=self.facility_alias.pk).exists())

        self.imported_record.refresh_from_db()
        self.assertEqual(self.imported_record.category, "General Nurse")
        self.assertEqual(self.imported_record.institution_name, "Lae School of Nursing")
        self.assertEqual(self.imported_record.workplace_address, "Port Moresby General Hospital")

        fact = NursingLifecycleFact.objects.get(snapshot=self.snapshot)
        self.assertEqual(fact.cadre, "Community Health Worker")
        self.assertEqual(fact.institution, "Atoifi Adventist College of Nursing")
        self.assertEqual(fact.facility, "Port Moresby General Hospital")
        self.assertTrue(AuditLog.objects.filter(action="REFERENCE_LABELS_NORMALIZED").exists())
