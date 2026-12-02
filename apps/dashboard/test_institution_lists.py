from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import Workbook

from apps.dashboard.institution_lists import recent_institution_lists_context
from apps.dashboard.models import NursingAnalyticsSnapshot
from apps.workforce.models import DataImportBatch, PracticingLicenseRecord, WorkforceSnapshot
from apps.workforce.services.ndata_workbook_import import NDataWorkbookImporter


def institution_workbook():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append([None] * 9)
    for index in range(36):
        sheet.append([index + 1, f"Graduate {index + 1}", "Provisional", "PRO", 7944 + index,
                      "9.07.2026", "Innovative University of Enga, Sopas campus", 2025,
                      "Bachelor in General Nursing"])
    content = BytesIO()
    workbook.save(content)
    return content.getvalue()


class InstitutionWorkbookTests(TestCase):
    def test_headerless_sheet_preserves_all_rows_and_does_not_replace_workforce_snapshot(self):
        snapshot = WorkforceSnapshot.objects.create(year=2025, total_nurses=999)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Enga.xlsx"
            path.write_bytes(institution_workbook())
            batch = NDataWorkbookImporter(path, sync_live_profiles=False).import_workbook()
            duplicate = NDataWorkbookImporter(path, sync_live_profiles=False).import_workbook()
        self.assertEqual(batch.processed_rows, 36)
        self.assertEqual(batch.sheets.get().metadata["first_data_row"], 2)
        self.assertEqual(batch.records.order_by("source_row").first().registration_no, "PROV-7944")
        self.assertEqual(batch.records.order_by("source_row").first().issued_date, date(2026, 7, 9))
        self.assertEqual(batch.records.order_by("source_row").last().source_row, 37)
        self.assertEqual(duplicate.processed_rows, 0)
        self.assertEqual(PracticingLicenseRecord.objects.count(), 36)
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.total_nurses, 999)

    def test_upload_preserves_original_filename_and_warns_for_unsupported_sheet(self):
        user = get_user_model().objects.create_user(username="import-nc", role="registrar", department="Nursing Council")
        self.client.force_login(user)
        response = self.client.post(reverse("import_data"), {
            "file": SimpleUploadedFile("Enga Pro list.xlsx", institution_workbook()), "confirmed": "1",
        })
        self.assertEqual(response.status_code, 302)
        batch = DataImportBatch.objects.get()
        self.assertEqual(batch.source_file_name, "Enga Pro list.xlsx")
        self.assertEqual(batch.processed_rows, 36)
        workbook = Workbook()
        workbook.active.append(["Unrelated data"])
        content = BytesIO()
        workbook.save(content)
        response = self.client.post(reverse("import_data"), {
            "file": SimpleUploadedFile("unsupported.xlsx", content.getvalue()), "confirmed": "1",
        })
        messages = [str(message) for message in response.wsgi_request._messages]
        self.assertTrue(any("No rows imported from unsupported.xlsx" in message for message in messages))


class InstitutionListAccessTests(TestCase):
    def setUp(self):
        self.nursing = get_user_model().objects.create_user(username="institution-nc", role="registrar", department="Nursing Council")
        self.medical = get_user_model().objects.create_user(username="institution-mb", role="registrar", department="Medical Board")
        self.nursing_batch = DataImportBatch.objects.create(source_file_name="Enga.xlsx", source_kind="ndata_workbook", status="completed")
        self.medical_batch = DataImportBatch.objects.create(source_file_name="CHW.xlsx", source_kind="medical_board_workbook", status="completed")
        self.add_record(self.nursing_batch, "nursingprofessional", "Enga", "Nursing Graduate")
        self.add_record(self.medical_batch, "communityhealthworker", "CHW School", "Medical Graduate")

    def add_record(self, batch, target, institution, name, row=2):
        return PracticingLicenseRecord.objects.create(batch=batch, target_model=target, institution_name=institution,
            full_name=name, record_type="provisional", source_sheet_name="Sheet1", source_row=row, record_year=2025)

    def test_each_scope_sees_its_institution_list_and_source_records(self):
        for user, scope, batch, institution, name, hidden in [
            (self.nursing, "nursing", self.nursing_batch, "Enga", "Nursing Graduate", "CHW School"),
            (self.medical, "medical", self.medical_batch, "CHW School", "Medical Graduate", "Enga"),
        ]:
            self.client.force_login(user)
            context = recent_institution_lists_context(user, scope)["recent_institution_lists"]
            self.assertEqual(context["total"], 1)
            self.assertEqual(context["rows"][0]["row_count"], 1)
            response = self.client.get(reverse("imported_institution_lists"))
            self.assertContains(response, institution)
            self.assertNotContains(response, hidden)
            response = self.client.get(context["rows"][0]["detail_url"])
            self.assertContains(response, name)
            self.assertContains(response, batch.source_file_name)

    def test_scope_parameter_cannot_grant_other_office_access(self):
        self.client.force_login(self.nursing)
        response = self.client.get(reverse("imported_institution_list_detail", args=[self.medical_batch.pk]),
                                   {"scope": "medical", "institution": "CHW School"})
        self.assertEqual(response.status_code, 404)
        self.client.force_login(self.medical)
        response = self.client.get(reverse("imported_institution_list_detail", args=[self.nursing_batch.pk]),
                                   {"scope": "nursing", "institution": "Enga"})
        self.assertEqual(response.status_code, 404)
        user = get_user_model().objects.create_user(username="student-import-list", role="student")
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("imported_institution_lists")).status_code, 404)

    def test_search_is_confined_to_selected_batch_and_institution(self):
        self.add_record(self.nursing_batch, "nursingprofessional", "Other School", "Other Graduate", row=3)
        self.client.force_login(self.nursing)
        url = reverse("imported_institution_list_detail", args=[self.nursing_batch.pk])
        response = self.client.get(url, {"institution": "Enga", "q": "Other"})
        self.assertContains(response, "No matching records.")
        self.assertEqual(response.context["total"], 1)
        self.assertEqual(response.context["page_obj"].paginator.count, 0)

    @override_settings(REGULATORY_ML_ENABLED=False)
    def test_section_is_on_both_dashboards_and_nursing_snapshot_dashboard(self):
        for user, dashboard, institution in [
            (self.nursing, "nursing_council_portal", "Enga"),
            (self.medical, "medical_board_portal", "CHW School"),
        ]:
            self.client.force_login(user)
            response = self.client.get(reverse(dashboard))
            self.assertContains(response, "Recently Imported Institution Lists")
            self.assertContains(response, institution)
            self.assertEqual(response.context["recent_institution_lists"]["total"], 1)
        NursingAnalyticsSnapshot.objects.create(source_file_name="snapshot.xlsx", source_file_hash="a" * 64, is_active=True)
        self.client.force_login(self.nursing)
        response = self.client.get(reverse("nursing_council_portal"))
        self.assertContains(response, "Recently Imported Institution Lists")
        self.assertEqual(response.context["recent_institution_lists"]["total"], 1)
