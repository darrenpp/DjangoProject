from datetime import date
from unittest.mock import patch
from tempfile import TemporaryDirectory
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from apps.workforce.models import DataImportBatch, PracticingLicenseRecord
from .atp_gender_report import build_atp_gender_payload, render_atp_gender_pdf


class ATPGenderReportTests(TestCase):
    def setUp(self):
        self.batch=DataImportBatch.objects.create(source_file_name="ATP source.xlsx",source_kind="ndata_workbook",status="completed")
        self.user=get_user_model().objects.create_user(username="gender-report",role="registrar",department="Nursing Council",role_approved=True,system_admin_approved=True)

    def add(self, year, gender, **kwargs):
        values=dict(source_row=PracticingLicenseRecord.objects.count()+1, batch=self.batch, record_type="practicing_license", target_model="nursingprofessional", record_year=year, full_name="Test Practitioner", gender=gender)
        values.update(kwargs)
        return PracticingLicenseRecord.objects.create(**values)

    def test_whole_scope_filters_normalization_and_reconciliation(self):
        self.add(2022,"Famale"); self.add(2026,"Mael",target_model="midwife")
        self.add(2024,""); self.add(2024,"04.01.1994")
        self.add(2021,"Female"); self.add(2026,"Male",record_type="full")
        self.add(2026,"Male",target_model="medicaldoctor")
        medical=DataImportBatch.objects.create(source_file_name="Medical.xlsx",source_kind="medical_board_workbook")
        self.add(2026,"Female",batch=medical)
        payload=build_atp_gender_payload(2022,2026)
        self.assertEqual(payload["total"],4)
        self.assertEqual([r["count"] for r in payload["gender_rows"]],[1,1,1,1])
        self.assertEqual(sum(r["total"] for r in payload["year_rows"]),4)
        self.assertEqual(payload["year_rows"][1]["total"],0)
        self.assertEqual(payload["source_rows"][0]["count"],4)
        self.assertEqual(PracticingLicenseRecord.objects.get(record_year=2022).gender,"Famale")

    def test_pdf_contains_source_method_and_empty_range(self):
        import fitz
        self.add(2022,"Female")
        data=render_atp_gender_pdf(build_atp_gender_payload(2022,2026))
        with fitz.open(stream=data,filetype="pdf") as pdf:
            text=" ".join(page.get_text() for page in pdf)
        for expected in ("ATP Gender Distribution", "ATP source.xlsx", "Gender value reconciliation", "not a verified headcount"):
            self.assertIn(expected,text)
        empty=build_atp_gender_payload(2023,2023)
        self.assertEqual(empty["total"],0)
        self.assertEqual(empty["gender_rows"][0]["percentage"],0)

    def test_permissions_year_validation_and_pdf_download(self):
        url=reverse("atp_gender_report")
        self.assertEqual(self.client.get(url).status_code,302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url,{"start_year":2026,"end_year":2022}).status_code,400)
        self.assertEqual(self.client.get(url,{"start_year":"invalid"}).status_code,400)
        self.assertEqual(self.client.get(url).status_code,200)
        with patch("apps.dashboard.views._store_generated_report") as store:
            response=self.client.get(url,{"start_year":2022,"end_year":2026,"format":"pdf"})
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.content.startswith(b"%PDF"))
        store.assert_called_once()
        self.user.department="Medical Board"; self.user.save(update_fields=["department"])
        self.assertEqual(self.client.get(url).status_code,404)

    def test_ai_uses_live_report_without_model_or_retrieval(self):
        from .staff_ai import build_staff_ai_chat_response, staff_ai_question_needs_knowledge_search
        self.add(2022,"Female"); self.add(2026,"Mael"); self.add(2024,"")
        question="what is the total ATP Gender Distribution between 2022- 2026"
        self.assertFalse(staff_ai_question_needs_knowledge_search(question))
        with patch("apps.dashboard.staff_ai.maybe_generate_live_staff_response") as model, patch("apps.dashboard.staff_ai.retrieve_assistant_sources") as retrieval:
            response=build_staff_ai_chat_response(self.user,question,persist=False)
        self.assertIn("3 ATP records",response["answer"])
        self.assertIn("Female: 1 (33.33%)",response["answer"])
        self.assertFalse(response["model_generated"])
        self.assertTrue(any("start_year=2022&end_year=2026" in link["url"] for link in response["links"]))
        model.assert_not_called(); retrieval.assert_not_called()
        self.add(2026,"Female")
        updated=build_staff_ai_chat_response(self.user,question,persist=False)
        self.assertIn("4 ATP records",updated["answer"])

    def test_ai_year_ranges_and_office_boundary(self):
        from .atp_gender_ai import atp_gender_answer, is_atp_gender_question
        self.add(2024,"Female"); self.add(2026,"Male")
        self.assertTrue(is_atp_gender_question("ATP male and female breakdown from 2022 to 2026"))
        self.assertFalse(is_atp_gender_question("Find ATP record RN-2026"))
        self.assertIn("1 ATP records",atp_gender_answer("ATP gender for 2024","nursing")["answer"])
        self.assertIn("Choose a start year",atp_gender_answer("ATP gender 2026 to 2022","nursing")["answer"])
        with patch("apps.dashboard.atp_gender_ai.build_atp_gender_payload") as query:
            response=atp_gender_answer("ATP gender 2022 to 2026","medical")
        query.assert_not_called()
        self.assertEqual(response["title"],"Office Scope Boundary")
