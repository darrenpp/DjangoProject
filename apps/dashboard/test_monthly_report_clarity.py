from datetime import date, timedelta
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.dashboard.models import GeneratedReportArtifact
from apps.dashboard.reports import (
    _build_platform_identifier_rows,
    _build_medical_pha_statistics,
    _build_nursing_pha_statistics,
    _future_date_exception_rows,
    build_monthly_analytics_payload,
    build_monthly_analytics_pdf,
)
from apps.workforce.models import DataImportBatch, MedicalDoctor, PracticingLicenseRecord


class MonthlyAnalyticsReportClarityTests(TestCase):
    def test_medical_monthly_report_has_id_audit_and_future_date_notes(self):
        MedicalDoctor.objects.create(
            first_name="Clarity",
            last_name="Doctor",
            registration_no="MB-CLARITY-1",
        )
        batch = DataImportBatch.objects.create(
            source_file_name="medical-clarity.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
            total_rows=2,
            processed_rows=2,
            completed_at=timezone.now(),
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="payment",
            target_model="medicaldoctor",
            source_sheet_name="ATP",
            source_row=1,
            record_year=2026,
            full_name="Future Date Doctor",
            registration_no="MB-CLARITY-1",
            payment_date=timezone.localdate() + timedelta(days=450),
        )

        payload = build_monthly_analytics_payload("medical")
        data = payload["medical"]

        id_rows = _build_platform_identifier_rows("medical", data)
        self.assertIn(["Medical Doctors", "1", "1", "0", "0", "Complete"], id_rows)
        self.assertIn(["Medical Board imported activity rows", "1", "1", "0", "0", "Complete"], id_rows)

        future_rows = _future_date_exception_rows(data)
        self.assertEqual(future_rows[0][1], "1")
        self.assertIn("Review source issued/payment dates", future_rows[0][2])

        pdf_bytes = build_monthly_analytics_pdf("medical")
        self.assertGreater(len(pdf_bytes), 1000)

    def test_medical_pha_statistics_group_collected_records_and_analysis(self):
        batch = DataImportBatch.objects.create(
            source_file_name="medical-pha.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
            total_rows=4,
            processed_rows=4,
            completed_at=timezone.now(),
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="practicing_license",
            target_model="medicaldoctor",
            source_sheet_name="Doctor ATP",
            source_row=1,
            record_year=2026,
            full_name="NCD Doctor",
            registration_no="MB-PHA-1",
            category="Medical Practitioner",
            workplace_address="Port Moresby General Hospital",
            province="NCD",
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="provisional",
            target_model="communityhealthworker",
            source_sheet_name="CHW Provisional",
            source_row=2,
            record_year=2026,
            full_name="Morobe CHW",
            practitioner_number="CHW-PHA-2",
            category="Community Health Worker",
            workplace_address="Lae Morobe Provincial Health Authority",
            province="",
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="payment",
            target_model="medicaldoctor",
            source_sheet_name="Payments",
            source_row=3,
            record_year=2026,
            full_name="Review Doctor One",
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="payment",
            target_model="medicaldoctor",
            source_sheet_name="Payments",
            source_row=4,
            record_year=2026,
            full_name="Review Doctor Two",
        )

        payload = build_monthly_analytics_payload("medical")
        statistics = payload["medical"]["pha_statistics"]
        rows_by_pha = {row["pha"]: row for row in statistics["rows"]}

        self.assertEqual(rows_by_pha["National Capital District PHA"]["doctor_records"], 1)
        self.assertEqual(rows_by_pha["Morobe Province PHA"]["chw_records"], 1)
        self.assertEqual(rows_by_pha["Province not captured / review"]["total_records"], 2)
        self.assertTrue(
            any(
                row[0] == "Largest PHA concentration"
                and "Province not captured" not in row[1]
                and "PHA" in row[1]
                for row in statistics["summary_rows"]
            )
        )
        self.assertTrue(statistics["chart_rows"])
        self.assertNotEqual(statistics["chart_rows"][0]["pha"], "Province not captured / review")
        self.assertIn("National Capital District PHA", {row["pha"] for row in statistics["chart_rows"]})

        direct_statistics = _build_medical_pha_statistics(list(PracticingLicenseRecord.objects.all()))
        self.assertEqual(direct_statistics["record_type_chart_rows"][0]["label"], "Payment")
        self.assertTrue(any(row["label"] == "Community Health Worker" for row in direct_statistics["cadre_chart_rows"]))

        pdf_bytes = build_monthly_analytics_pdf("medical")
        self.assertGreater(len(pdf_bytes), 1000)

    def test_medical_pha_pdf_export_uses_pha_title_and_filename(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username="medical-pha-registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.client.force_login(user)
            response = self.client.get(reverse("export_monthly_analytics_pdf"), {"office": "medical"})

            self.assertEqual(response.status_code, 200)
            self.assertIn(
                'filename="ndoh_medical_board_pha_statistics_report.pdf"',
                response["Content-Disposition"],
            )
            artifact = GeneratedReportArtifact.objects.latest("generated_at")
            self.assertEqual(artifact.title, "Medical Board PHA statistics report")
            self.assertEqual(artifact.filename, "ndoh_medical_board_pha_statistics_report.pdf")

    def test_nursing_pha_statistics_include_required_management_breakdowns(self):
        current_year = timezone.localdate().year
        batch = DataImportBatch.objects.create(
            source_file_name="nursing-pha.xlsx",
            source_kind="ndata_workbook",
            status="completed",
            total_rows=4,
            processed_rows=4,
            completed_at=timezone.now(),
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="practicing_license",
            target_model="nursingprofessional",
            source_sheet_name="ATP",
            source_row=1,
            record_year=current_year,
            full_name="NCD Nurse",
            registration_no="NC-PHA-1",
            category="Registered Nurse",
            workplace_address="Port Moresby General Hospital",
            institution_name="Pacific Adventist University",
            province="NCD",
            date_of_birth=date(1994, 3, 1),
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="full_approved",
            target_model="midwife",
            source_sheet_name="Full Licence",
            source_row=2,
            record_year=current_year,
            full_name="Morobe Midwife",
            practitioner_number="NC-PHA-2",
            category="Midwife",
            workplace_address="Lae Provincial Hospital",
            institution_name="Lutheran School of Nursing",
            province="Morobe",
            date_of_birth=date(1984, 7, 12),
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="provisional",
            target_model="nurseaide",
            source_sheet_name="Provisional",
            source_row=3,
            record_year=current_year,
            full_name="Morobe Nurse Aide",
            registration_no="NC-PHA-3",
            category="Nurse Aide",
            workplace_address="Lae Provincial Hospital",
            institution_name="Lutheran School of Nursing",
            province="Morobe Province",
            date_of_birth=date(2004, 1, 20),
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="payment",
            target_model="medicaldoctor",
            source_sheet_name="Medical Payment",
            source_row=4,
            record_year=current_year,
            full_name="Scoped Out Doctor",
            registration_no="MB-SCOPED-OUT",
            province="Western Province",
        )

        payload = build_monthly_analytics_payload("nursing")
        data = payload["nursing"]
        statistics = data["pha_statistics"]
        rows_by_pha = {row["pha"]: row for row in statistics["rows"]}

        self.assertEqual(data["total_records"], 3)
        self.assertEqual(rows_by_pha["National Capital District PHA"]["nurse_records"], 1)
        self.assertEqual(rows_by_pha["Morobe Province PHA"]["midwife_records"], 1)
        self.assertEqual(rows_by_pha["Morobe Province PHA"]["nurse_aide_records"], 1)
        self.assertIn("25-34", {row["label"] for row in statistics["age_chart_rows"]})
        self.assertTrue(any(row["facility"] == "Lae Provincial Hospital" and row["worker_count"] == 2 for row in statistics["facility_rows"]))
        self.assertTrue(any(row["institution"] == "Lutheran School of Nursing" and row["worker_count"] == 2 for row in statistics["institution_rows"]))
        self.assertTrue(any(row["label"] == "Competency met / full licence approved" for row in statistics["competency_status_rows"]))
        self.assertTrue(any(row["label"] == "Current-year practising licence" for row in statistics["licence_status_rows"]))
        self.assertTrue(any(row[0] == "Dominant age distribution" for row in statistics["summary_rows"]))

        direct_statistics = _build_nursing_pha_statistics(list(PracticingLicenseRecord.objects.filter(target_model__in=["nursingprofessional", "midwife", "nurseaide"])))
        self.assertTrue(any(row["label"] == "Midwife" for row in direct_statistics["cadre_chart_rows"]))

        pdf_bytes = build_monthly_analytics_pdf("nursing")
        self.assertGreater(len(pdf_bytes), 1000)

    def test_nursing_pha_pdf_export_uses_pha_title_filename_and_scope_guard(self):
        user_model = get_user_model()
        nursing_user = user_model.objects.create_user(
            username="nursing-pha-registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        medical_user = user_model.objects.create_user(
            username="medical-cannot-export-nursing",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.client.force_login(nursing_user)
            response = self.client.get(reverse("export_monthly_analytics_pdf"), {"office": "nursing"})

            self.assertEqual(response.status_code, 200)
            self.assertIn(
                'filename="ndoh_nursing_council_pha_statistics_report.pdf"',
                response["Content-Disposition"],
            )
            artifact = GeneratedReportArtifact.objects.latest("generated_at")
            self.assertEqual(artifact.title, "Nursing Council PHA statistics report")
            self.assertEqual(artifact.filename, "ndoh_nursing_council_pha_statistics_report.pdf")

            self.client.force_login(medical_user)
            denied_response = self.client.get(reverse("export_monthly_analytics_pdf"), {"office": "nursing"})
            self.assertEqual(denied_response.status_code, 404)
