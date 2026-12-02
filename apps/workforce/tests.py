from datetime import date
from decimal import Decimal
from io import BytesIO
import os
from tempfile import NamedTemporaryFile, TemporaryDirectory

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from openpyxl import Workbook
from rest_framework.test import APIClient

from apps.competency.models import CompetencyAssessment
from apps.dashboard.models import Receipt
from apps.documents.models import Document
from apps.workforce.models import (
    Application,
    ApplicationChecklistItem,
    ApplicationFormResponse,
    AuditLog,
    DeceasedNotification,
    EmploymentRecord,
    EmployerVerificationRequest,
    ApplicationPathway,
    Cadre,
    DeclarationTemplate,
    DocumentRequirement,
    DynamicFormDefinition,
    FeeSchedule,
    CommunityHealthWorker,
    DataImportBatch,
    DocumentType,
    MedicalDoctor,
    Midwife,
    NurseAide,
    NursingProfessional,
    IssuedLicenceDocument,
    NursingIdentifierSequence,
    PracticingLicenseRecord,
    Qualification,
    RegulatoryBody,
    SupervisorAssignment,
    TrainingInstitution,
)
from apps.workforce.services.nursing_identifiers import (
    NursingIdentifierConfigurationError,
    allocate_nursing_identifier,
    ensure_full_licence_identifiers,
)
from apps.workforce.services.identity_assurance import (
    build_identity_assurance_review,
    identity_assurance_errors,
    mark_identity_verified,
)
from apps.notifications.models import EnquiryMessageAttachment, EnquiryThread, Notification
from apps.workforce.forms import (
    MedicalBoardAccreditationChecklistForm,
    MedicalBoardChwRegistrationForm,
    MedicalBoardPrivateHealthFacilityChecklistForm,
    MedicalBoardRenewalRegistrationForm,
    MedicalBoardSpecialistApplicationForm,
    MedicalBoardTrainingCollegeFacilityForm,
    MedicalDoctorPublicRegistrationForm,
    NC2FullLicenceForm,
    NC2FullRegistrationChecklistForm,
    NC6NursingCompetencyForm,
    NursingPublicRegistrationForm,
)
from apps.workforce.services.nursing_council_workflows import (
    NURSING_COUNCIL_CODE,
    NursingCouncilValidationService,
    allocate_atp_number,
    approve_deceased_notification,
    approve_nursing_application,
    build_nursing_workflow_rows,
    build_public_form_guide,
    complete_supervisor_competency,
    create_deceased_notification,
    create_employer_verification_request,
    create_supervisor_assignment,
    ensure_nursing_council_configuration,
    generate_application_checklist,
    search_public_nursing_register,
)
from apps.workforce.services.medical_board_workflows import (
    MEDICAL_BOARD_CODE,
    FORM_DEFINITIONS as MEDICAL_BOARD_FORM_DEFINITIONS,
    PATHWAY_DEFINITIONS as MEDICAL_BOARD_PATHWAY_DEFINITIONS,
    ensure_medical_board_configuration,
)
from apps.workforce.services.licence_issuance import issue_application_licence_document
from apps.workforce.services.ai_import_cleanser import cleanse_import_row
from apps.workforce.services.medical_board_workbook_import import (
    MedicalBoardWorkbookImporter,
    is_medical_board_chw_workbook,
)
from apps.workforce.services.medical_board_legacy_import import MedicalBoardLegacyWorkbookImporter
from apps.workforce.services.ndata_workbook_import import infer_target_model


class NDataCadreClassificationTests(TestCase):
    def test_explicit_nursing_cadre_takes_precedence_over_community_health_qualification(self):
        self.assertEqual(
            infer_target_model(
                category="Specialist Maternal and Child Health Nurse",
                qualification="Bachelor of Community Health",
                registration_no="G 5327",
            ),
            "nursingprofessional",
        )
        self.assertEqual(
            infer_target_model(
                category="Specialist Midwife",
                qualification="Community Health and Midwifery",
                registration_no="PG 108",
            ),
            "midwife",
        )


def _medical_board_chw_workbook_bytes():
    workbook = Workbook()
    chw_sheet = workbook.active
    chw_sheet.title = "CHW"
    chw_sheet.append(["CERT #", "Date", "Name", "Address", "Qualifications", "Receipt No.", "Remarks"])
    chw_sheet.append([
        "1",
        "05.09.85",
        "RURI, YEME",
        "BUNAPAS HEALTH CENTRE BOX 1080, MADANG PROVINCE",
        "APO CERT (GAUBIN) 1976",
        "AR-5901",
        "P#: 016835 APPROVED: 05.09.85",
    ])

    atp_sheet = workbook.create_sheet("ATP DATABASE ONLY")
    atp_sheet.append(["CERT #", "Date", "Name", "ARCH#", "2024", None])
    atp_sheet.append(["1", "05.09.85", "RURI, YEME", "CHW01", "05.03.2024 K15", "R00001699968"])

    pending_sheet = workbook.create_sheet("NOT ON DATABASE CHW")
    pending_sheet.append(["Registry #", "Date", "Name", "Address", "Qualifications\\DESIGNATION", "Receipt No.", "Remarks"])
    pending_sheet.append([None, "13.04.2018", "LUCAS BALPHINA", "KUNDIAWA", "CERTIFICATE", "G548197", "STUDENT ID-160043"])

    school_sheet = workbook.create_sheet("SCHOOL ADDRESS")
    school_sheet.append(["SCHOOL ADDRESS"])
    school_sheet.append([])
    school_sheet.append([None, "SCHOOLS", "PROVINCES", "ADDRESSES"])
    school_sheet.append(["1", "RUMGINAE", "WESTERN", "RUMGINAE CHWTS P O BOX 34, KIUNGA"])

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _medical_board_legacy_workbook_bytes():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "ALL OVERSESA MEMBERS MB"
    sheet.append([
        "No. ",
        "Doctors Name",
        "Nationality",
        "ARC#",
        "Qualification/DESIGNATION",
        "App for",
        "Year",
        "Employer",
        "ATP / Full R C",
        "ATP DATE",
        "RECIEPT#",
        "PROV MLT#/NOS",
        "SPEC#",
        "Medical Practioners#",
        "REMARKS",
    ])
    sheet.append(["1", "SIOK TAN", "SINGAPORE", "MB.01", "MBBS", None, "2025", "YWAM", "FULL", "24.06.2025", "R00001940233", None, None, "134", None])
    sheet.append(["2", "HEE KYUN KOOK", "KOREA", "MB.01", "PARAMEDIC", None, "2025", "GLOBAL MISSION", None, None, None, None, None, None, "NO ADDITIONAL INFORMATION"])

    eho_sheet = workbook.create_sheet("EHO")
    eho_sheet.append([])
    eho_sheet.append([])
    eho_sheet.append([None, "Officer Name ", "MB Rego CARD# ", "ATP / FRC", "Registration Date", "LAST ATP Year", "Practisioners #", "Qualification", "Province", "Reciept No#", "REMARKS"])
    eho_sheet.append(["1", "Aaron Gwamatae", "301", None, "1990", "2006", "P#022372", "Diploma in Health Science", "MADANG", "RG5181", "Last ATP01.08.2006 Sect 15"])

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


class ProfessionalDetailAccessTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.medical_registrar = user_model.objects.create_user(
            username="medical_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        self.nursing_registrar = user_model.objects.create_user(
            username="nursing_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        self.professional = NursingProfessional.objects.create(
            first_name="Apiasets",
            last_name="Nurse",
            registration_no="NC-23228",
            email="apiasets@example.test",
        )

    def test_records_list_uses_model_aware_detail_link_for_professionals(self):
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("record_list", args=["nursingprofessional"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            reverse("record_detail", args=["nursingprofessional", self.professional.pk]),
        )
        self.assertNotContains(
            response,
            reverse("professional_detail", args=[self.professional.pk]),
        )

    def test_existing_professional_detail_url_allows_records_hub_staff(self):
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("professional_detail", args=[self.professional.pk]))

        self.assertEqual(response.status_code, 200)

    def test_medical_board_staff_cannot_access_nursing_professional_records(self):
        self.client.force_login(self.medical_registrar)

        list_response = self.client.get(reverse("record_list", args=["nursingprofessional"]))
        detail_response = self.client.get(reverse("professional_detail", args=[self.professional.pk]))

        self.assertEqual(list_response.status_code, 404)
        self.assertEqual(detail_response.status_code, 404)

    def test_chw_record_edit_shows_and_saves_employment_status(self):
        chw = CommunityHealthWorker.objects.create(
            first_name="Yongafen",
            last_name="Jennifer",
            applicant_type="national",
            registration_no="CHW-5886",
            registration_number="MB-PN-2008-000235",
            nationality="PNG",
            full_address="KUMIN CHWTSP O BOX 69, MENDI SOUTHERN H'LANDS PROVINCE",
        )
        content_type = ContentType.objects.get_for_model(chw)
        EmploymentRecord.objects.create(
            content_type=content_type,
            object_id=chw.pk,
            employment_status="unknown",
            is_current=True,
        )

        self.client.force_login(self.medical_registrar)
        edit_url = reverse("record_update", args=["communityhealthworker", chw.pk])
        response = self.client.get(edit_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Employment status")
        self.assertContains(response, 'value="unknown"')

        response = self.client.post(edit_url, {
            "title": "",
            "first_name": "Yongafen",
            "middle_name": "",
            "last_name": "Jennifer",
            "applicant_type": "national",
            "registration_no": "CHW-5886",
            "gender": "",
            "date_of_birth": "",
            "marital_status": "",
            "nationality": "PNG",
            "primary_phone": "",
            "email": "",
            "full_address": "KUMIN CHWTSP O BOX 69, MENDI SOUTHERN H'LANDS PROVINCE",
            "province": "",
            "registration_number": "MB-PN-2008-000235",
            "cadre": "",
            "is_active": "on",
            "community_id": "",
            "training_level": "",
            "employment_status": "employed",
        })

        self.assertRedirects(response, reverse("record_detail", args=["communityhealthworker", chw.pk]))
        self.assertEqual(
            EmploymentRecord.objects.get(content_type=content_type, object_id=chw.pk).employment_status,
            "employed",
        )


class RecordHubOfficeScopeTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.medical_registrar = user_model.objects.create_user(
            username="medical_board_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        self.nursing_registrar = user_model.objects.create_user(
            username="nursing_council_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        self.nurse = NursingProfessional.objects.create(
            first_name="Nora",
            last_name="Nurse",
            registration_no="NC-100",
            email="nora@example.test",
        )
        self.midwife = Midwife.objects.create(
            first_name="Mira",
            last_name="Midwife",
            registration_no="MW-100",
            email="mira@example.test",
        )
        self.nurse_aide = NurseAide.objects.create(
            first_name="Ari",
            last_name="Aide",
            registration_no="NA-100",
            email="ari@example.test",
        )
        self.doctor = MedicalDoctor.objects.create(
            first_name="Dina",
            last_name="Doctor",
            registration_no="MD-100",
            email="dina@example.test",
        )
        self.chw = CommunityHealthWorker.objects.create(
            first_name="Chris",
            last_name="Worker",
            registration_no="CHW-100",
            email="chris@example.test",
        )
        self.nursing_application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(self.nurse),
            object_id=self.nurse.pk,
            form_code="NC3",
            pathway="other",
            form_title="Nursing renewal",
        )
        self.medical_application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(self.doctor),
            object_id=self.doctor.pk,
            form_code="MD2",
            pathway="medical_board",
            form_title="Medical renewal",
        )
        self.nursing_receipt = Receipt.objects.create(
            user=self.nursing_registrar,
            application=self.nursing_application,
            receipt_number="NC-RCT-100",
            amount="50.00",
            status="completed",
        )
        self.medical_receipt = Receipt.objects.create(
            user=self.medical_registrar,
            application=self.medical_application,
            receipt_number="MB-RCT-100",
            amount="75.00",
            status="completed",
        )
        self.imported_nursing_receipt = Receipt.objects.create(
            receipt_number="NC-IMPORT-100",
            amount="25.00",
            description="N-DATA imported receipt",
            status="completed",
        )
        self.system_admin = user_model.objects.create_user(
            username="system_admin",
            password="StrongPass123!",
            role="admin",
            is_superuser=True,
            is_staff=True,
        )
        self.nursing_import_batch = DataImportBatch.objects.create(
            source_file_name="nursing-atp.xlsx",
            source_kind="nursing_workbook",
            status="completed",
        )

    def test_medical_board_records_hub_excludes_nursing_record_types(self):
        self.client.force_login(self.medical_registrar)

        response = self.client.get(reverse("records_home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Medical Board Records Hub")
        self.assertContains(response, "Medical Doctors")
        self.assertContains(response, "Community Health Workers")
        self.assertNotContains(response, "Nursing Professionals")
        self.assertNotContains(response, "Nurse Aides")
        self.assertNotContains(response, "Midwifes")
        visible_slugs = {item["slug"] for item in response.context["models"]}
        self.assertNotIn("user", visible_slugs)
        self.assertNotIn("report", visible_slugs)
        self.assertNotIn("ocrdocument", visible_slugs)

    def test_nursing_council_records_hub_excludes_medical_record_types(self):
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("records_home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nursing Council Records Hub")
        self.assertContains(response, "Nursing Professionals")
        self.assertContains(response, "Nurse Aides")
        self.assertContains(response, "Midwifes")
        self.assertNotContains(response, "Medical Doctors")
        self.assertNotContains(response, "Community Health Workers")
        visible_slugs = {item["slug"] for item in response.context["models"]}
        self.assertNotIn("user", visible_slugs)
        self.assertNotIn("report", visible_slugs)
        self.assertNotIn("ocrdocument", visible_slugs)

    def test_office_registrar_can_delete_scoped_professional_records(self):
        self.client.force_login(self.medical_registrar)

        response = self.client.post(reverse("record_delete", args=["medicaldoctor", self.doctor.pk]))

        self.assertRedirects(response, reverse("record_list", args=["medicaldoctor"]))
        self.assertFalse(MedicalDoctor.objects.filter(pk=self.doctor.pk).exists())

    def test_nursing_professionals_list_uses_server_side_datatable_and_crud_actions(self):
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("record_list", args=["nursingprofessional"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="recordsHubTable"')
        self.assertContains(response, 'data-server-side="1"')
        self.assertContains(response, 'id="recordsTableFilterForm"')
        self.assertContains(response, 'id="recordsPageLength"')
        self.assertContains(response, 'id="recordsGlobalSearch"')
        self.assertContains(response, "First")
        self.assertContains(response, "Previous")
        self.assertContains(response, "Next")
        self.assertContains(response, "Last")
        self.assertContains(response, "Showing 1-1 of 1")
        self.assertContains(response, reverse("record_list_data", args=["nursingprofessional"]))
        self.assertContains(response, reverse("record_create", args=["nursingprofessional"]))
        self.assertContains(response, reverse("record_detail", args=["nursingprofessional", self.nurse.pk]))
        self.assertContains(response, reverse("record_update", args=["nursingprofessional", self.nurse.pk]))
        self.assertContains(response, reverse("record_delete", args=["nursingprofessional", self.nurse.pk]))

    def test_nursing_professionals_datatable_endpoint_searches_sorts_and_returns_crud_actions(self):
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("record_list_data", args=["nursingprofessional"]), {
            "draw": "3",
            "start": "0",
            "length": "25",
            "search[value]": "Nora",
            "order[0][column]": "3",
            "order[0][dir]": "asc",
            "columns[3][name]": "first_name",
        })

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["draw"], 3)
        self.assertEqual(payload["recordsFiltered"], 1)
        self.assertEqual(payload["data"][0]["first_name"], "Nora")
        self.assertIn(reverse("record_detail", args=["nursingprofessional", self.nurse.pk]), payload["data"][0]["actions"])
        self.assertIn(reverse("record_update", args=["nursingprofessional", self.nurse.pk]), payload["data"][0]["actions"])
        self.assertIn(reverse("record_delete", args=["nursingprofessional", self.nurse.pk]), payload["data"][0]["actions"])

    def test_practicing_license_records_datatable_searches_person_name_and_returns_edit_action(self):
        record = PracticingLicenseRecord.objects.create(
            batch=self.nursing_import_batch,
            record_type="practicing_license",
            target_model="nursingprofessional",
            source_sheet_name="ATP RECORD 2026",
            source_row=17,
            record_year=2026,
            full_name="Berek Erita Hoare",
            registration_no="NC-ATP-100",
            practitioner_number="PN-ATP-100",
            category="Registered Nurse",
        )
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("record_list_data", args=["practicinglicenserecord"]), {
            "draw": "4",
            "start": "0",
            "length": "25",
            "search[value]": "BEREK ERITA HOARE",
        })

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["draw"], 4)
        self.assertEqual(payload["recordsFiltered"], 1)
        self.assertEqual(payload["data"][0]["full_name"], "Berek Erita Hoare")
        self.assertIn(reverse("record_detail", args=["practicinglicenserecord", record.pk]), payload["data"][0]["actions"])
        self.assertIn(reverse("record_update", args=["practicinglicenserecord", record.pk]), payload["data"][0]["actions"])

    def test_nursing_professionals_list_keeps_page_size_in_pagination_links(self):
        for index in range(30):
            NursingProfessional.objects.create(
                first_name=f"Paged {index}",
                last_name="Nurse",
                registration_no=f"NC-PAGE-{index}",
            )
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("record_list", args=["nursingprofessional"]), {"per_page": "25"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Showing 1-25 of 31")
        self.assertContains(response, "Page 1 of 2")
        self.assertContains(response, "per_page=25&amp;page=2")

    def test_system_admin_can_use_generic_delete(self):
        doctor = MedicalDoctor.objects.create(
            first_name="Delete",
            last_name="Test",
            registration_no="MD-DELETE",
        )
        self.client.force_login(self.system_admin)

        response = self.client.post(reverse("record_delete", args=["medicaldoctor", doctor.pk]))

        self.assertRedirects(response, reverse("record_list", args=["medicaldoctor"]))
        self.assertFalse(MedicalDoctor.objects.filter(pk=doctor.pk).exists())

    def test_receipt_records_are_separated_by_office(self):
        self.client.force_login(self.medical_registrar)

        medical_response = self.client.get(reverse("record_list", args=["receipt"]))

        self.assertEqual(medical_response.status_code, 200)
        self.assertContains(medical_response, self.medical_receipt.receipt_number)
        self.assertNotContains(medical_response, self.nursing_receipt.receipt_number)
        self.assertNotContains(medical_response, self.imported_nursing_receipt.receipt_number)

        self.client.force_login(self.nursing_registrar)
        nursing_response = self.client.get(reverse("record_list", args=["receipt"]))

        self.assertEqual(nursing_response.status_code, 200)
        self.assertContains(nursing_response, self.nursing_receipt.receipt_number)
        self.assertContains(nursing_response, self.imported_nursing_receipt.receipt_number)
        self.assertNotContains(nursing_response, self.medical_receipt.receipt_number)

    def test_medical_board_can_open_chw_import_record_from_ndata_workbook(self):
        ndata_batch = DataImportBatch.objects.create(
            source_file_name="2026 Current ATP-DATA Statistics & Tracking latest.xlsx",
            source_kind="ndata_workbook",
            status="completed",
        )
        chw_import_record = PracticingLicenseRecord.objects.create(
            batch=ndata_batch,
            source_sheet_name="ATP RECORD 2026",
            source_row=1110,
            record_type="practicing_license",
            target_model="communityhealthworker",
            full_name="Aine Tongamp",
            registration_no="G 7383",
            record_year=2026,
        )

        self.client.force_login(self.medical_registrar)
        detail_response = self.client.get(reverse("record_detail", args=["practicinglicenserecord", chw_import_record.pk]))
        edit_response = self.client.get(reverse("record_update", args=["practicinglicenserecord", chw_import_record.pk]))

        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, "Aine Tongamp")
        self.assertEqual(edit_response.status_code, 200)
        self.assertIn(ndata_batch, list(edit_response.context["form"].fields["batch"].queryset))

        self.client.force_login(self.nursing_registrar)
        nursing_response = self.client.get(reverse("record_detail", args=["practicinglicenserecord", chw_import_record.pk]))
        nursing_edit_response = self.client.get(reverse("record_update", args=["practicinglicenserecord", chw_import_record.pk]))

        self.assertEqual(nursing_response.status_code, 404)
        self.assertEqual(nursing_edit_response.status_code, 404)

    def test_medical_board_edit_form_uses_medical_cadres_and_specialty_dropdown(self):
        Cadre.objects.create(name="Nursing", category="nursing")
        Cadre.objects.create(name="Midwifery", category="midwifery")
        self.client.force_login(self.medical_registrar)

        response = self.client.get(reverse("record_update", args=["medicaldoctor", self.doctor.pk]))

        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertIsInstance(form.fields["specialty"].widget, forms.Select)
        self.assertIn("public_health", [value for value, _label in form.fields["specialty"].choices])
        cadre_names = set(form.fields["cadre"].queryset.values_list("name", flat=True))
        self.assertIn("Medical Doctor", cadre_names)
        self.assertIn("Medical Specialist", cadre_names)
        self.assertNotIn("Nursing", cadre_names)
        self.assertNotIn("Midwifery", cadre_names)

    def test_nursing_edit_form_does_not_offer_medical_board_cadres(self):
        Cadre.objects.create(name="Medical Doctor", category="medical")
        Cadre.objects.create(name="Community Health Worker", category="chw")
        self.client.force_login(self.nursing_registrar)

        response = self.client.get(reverse("record_update", args=["nursingprofessional", self.nurse.pk]))

        self.assertEqual(response.status_code, 200)
        cadre_names = set(response.context["form"].fields["cadre"].queryset.values_list("name", flat=True))
        self.assertIn("Nursing", cadre_names)
        self.assertNotIn("Medical Doctor", cadre_names)
        self.assertNotIn("Community Health Worker", cadre_names)

    def test_document_type_records_are_separated_by_office(self):
        nursing_doc = DocumentType.objects.create(
            name="Nursing transcript",
            description="Nursing Council document requirement: Transcript",
            is_required=True,
        )
        medical_doc = DocumentType.objects.create(
            name="Medical board qualification",
            description="Medical Board document requirement: Qualification evidence",
            is_required=True,
        )

        self.client.force_login(self.medical_registrar)
        medical_response = self.client.get(reverse("record_list", args=["documenttype"]))

        self.assertEqual(medical_response.status_code, 200)
        self.assertIn(medical_doc, list(medical_response.context["objects"]))
        self.assertNotIn(nursing_doc, list(medical_response.context["objects"]))

        self.client.force_login(self.nursing_registrar)
        nursing_response = self.client.get(reverse("record_list", args=["documenttype"]))

        self.assertEqual(nursing_response.status_code, 200)
        self.assertIn(nursing_doc, list(nursing_response.context["objects"]))
        self.assertNotIn(medical_doc, list(nursing_response.context["objects"]))

    def test_medical_specialist_records_hub_view_is_medical_only(self):
        self.doctor.specialty = "public_health"
        self.doctor.save(update_fields=["specialty"])
        self.client.force_login(self.medical_registrar)

        home_response = self.client.get(reverse("records_home"))
        list_response = self.client.get(reverse("record_list", args=["medicalspecialist"]))

        self.assertEqual(home_response.status_code, 200)
        self.assertContains(home_response, "Medical Specialists")
        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, "Dina")

        self.client.force_login(self.nursing_registrar)
        nursing_response = self.client.get(reverse("record_list", args=["medicalspecialist"]))

        self.assertEqual(nursing_response.status_code, 404)

    def test_import_record_editor_scopes_batches_and_target_models(self):
        medical_batch = DataImportBatch.objects.create(
            source_file_name="medical.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
        )
        nursing_batch = DataImportBatch.objects.create(
            source_file_name="nursing.xlsx",
            source_kind="ndata_workbook",
            status="completed",
        )

        self.client.force_login(self.medical_registrar)
        medical_response = self.client.get(reverse("record_create", args=["practicinglicenserecord"]))

        self.assertEqual(medical_response.status_code, 200)
        self.assertIn(medical_batch, list(medical_response.context["form"].fields["batch"].queryset))
        self.assertNotIn(nursing_batch, list(medical_response.context["form"].fields["batch"].queryset))
        medical_targets = {value for value, _label in medical_response.context["form"].fields["target_model"].choices}
        self.assertIn("medicaldoctor", medical_targets)
        self.assertIn("communityhealthworker", medical_targets)
        self.assertIn("other", medical_targets)
        self.assertNotIn("nursingprofessional", medical_targets)

        self.client.force_login(self.nursing_registrar)
        nursing_response = self.client.get(reverse("record_create", args=["practicinglicenserecord"]))

        self.assertEqual(nursing_response.status_code, 200)
        self.assertIn(nursing_batch, list(nursing_response.context["form"].fields["batch"].queryset))
        self.assertNotIn(medical_batch, list(nursing_response.context["form"].fields["batch"].queryset))
        nursing_targets = {value for value, _label in nursing_response.context["form"].fields["target_model"].choices}
        self.assertIn("nursingprofessional", nursing_targets)
        self.assertNotIn("medicaldoctor", nursing_targets)

    def test_staff_record_update_upgrades_provisional_to_full_licence_then_atp(self):
        batch = DataImportBatch.objects.create(
            source_file_name="licence-lifecycle.xlsx",
            source_kind="ndata_workbook",
            status="completed",
        )
        record = PracticingLicenseRecord.objects.create(
            batch=batch,
            record_type="provisional",
            target_model="nursingprofessional",
            source_sheet_name="PROVISIONAL",
            source_row=72,
            record_year=2025,
            full_name="Lina Lifecycle",
            first_name="Lina",
            last_name="Lifecycle",
            registration_no="PRO 72",
        )
        update_url = reverse("record_update", args=["practicinglicenserecord", record.pk])
        payload = {
            "batch": str(batch.pk),
            "sheet": "",
            "record_type": "full_approved",
            "target_model": "nursingprofessional",
            "source_sheet_name": "PROVISIONAL",
            "source_row": "72",
            "record_year": "2025",
            "full_name": "Lina Lifecycle",
            "first_name": "Lina",
            "last_name": "Lifecycle",
            "gender": "",
            "date_of_birth": "",
            "registration_no": "PRO 72",
            "practitioner_number": "",
            "applicant_type": "",
            "nationality": "",
            "qualification_name": "",
            "category": "",
            "institution_name": "",
            "workplace_address": "",
            "province": "",
            "issued_date": "",
            "payment_date": "",
            "amount": "",
            "renewal_fee": "",
            "overseas_fee": "",
            "penalty_fee": "",
            "late_fee": "",
            "reference_number": "",
            "payment_method": "",
            "raw_payload": "{}",
        }

        self.client.force_login(self.nursing_registrar)
        full_response = self.client.post(update_url, payload, follow=True)

        self.assertEqual(full_response.status_code, 200)
        self.assertContains(full_response, "Licence status upgraded from Provisional Licence to Full Licence.")
        self.assertContains(full_response, "Licence lifecycle status")
        self.assertContains(full_response, "Full Licence has been approved")
        record.refresh_from_db()
        self.assertEqual(record.record_type, "full_approved")
        full_audit = AuditLog.objects.filter(
            action="OPERATIONAL_RECORD_UPDATED",
            entity_type="PracticingLicenseRecord",
            entity_id=str(record.pk),
        ).latest("pk")
        self.assertEqual(full_audit.old_values_json["lifecycle_status"], "Provisional Licence")
        self.assertEqual(full_audit.new_values_json["lifecycle_status"], "Full Licence")

        payload["record_type"] = "practicing_license"
        atp_response = self.client.post(update_url, payload, follow=True)

        self.assertEqual(atp_response.status_code, 200)
        self.assertContains(atp_response, "Licence status upgraded from Full Licence to Authority to Practice (ATP).")
        self.assertContains(atp_response, "Authority to Practice is the current licence stage.")
        record.refresh_from_db()
        self.assertEqual(record.record_type, "practicing_license")
        atp_audit = AuditLog.objects.filter(
            action="OPERATIONAL_RECORD_UPDATED",
            entity_type="PracticingLicenseRecord",
            entity_id=str(record.pk),
        ).latest("pk")
        self.assertEqual(atp_audit.old_values_json["lifecycle_status"], "Full Licence")
        self.assertEqual(atp_audit.new_values_json["lifecycle_status"], "Authority to Practice (ATP)")


class MobileDataCollectionApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.medical_registrar = user_model.objects.create_user(
            username="medical_mobile_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        self.nursing_registrar = user_model.objects.create_user(
            username="nursing_mobile_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        self.client = APIClient()

    def test_mobile_bootstrap_is_scoped_to_medical_board_forms(self):
        self.client.force_authenticate(user=self.medical_registrar)

        response = self.client.get(reverse("workforce_api:mobile_bootstrap"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["officer"]["office_scope"], "medical")
        self.assertIn("CHW1", response.data["enabled_forms"])
        self.assertIn("MBSP", response.data["enabled_forms"])
        self.assertNotIn("NC1", response.data["enabled_forms"])

    def test_medical_mobile_user_cannot_sync_nursing_form(self):
        self.client.force_authenticate(user=self.medical_registrar)

        response = self.client.post(
            reverse("workforce_api:mobile_sync_batch"),
            {
                "device_id": "device-1",
                "client_batch_id": "batch-1",
                "records": [{
                    "client_record_id": "nursing-cross-office",
                    "office_scope": "nursing",
                    "form_code": "NC1",
                    "target_model": "healthstudent",
                    "person": {"first_name": "Mary", "last_name": "Kila"},
                }],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["accepted"], [])
        self.assertEqual(len(response.data["rejected"]), 1)
        self.assertFalse(Application.objects.filter(payload__client_record_id="nursing-cross-office").exists())

    def test_mobile_sync_creates_pending_application_and_is_idempotent(self):
        payload = {
            "device_id": "device-2",
            "client_batch_id": "batch-2",
            "app_version": "1.0.0",
            "records": [{
                "client_record_id": "medical-chw-1",
                "office_scope": "medical",
                "form_code": "CHW1",
                "target_model": "communityhealthworker",
                "person": {
                    "first_name": "Ally",
                    "last_name": "Mark",
                    "primary_phone": "70000000",
                },
                "qualification": {"training_level": "CHW"},
                "payload": {"declaration_accepted": True},
            }],
        }
        self.client.force_authenticate(user=self.medical_registrar)

        first_response = self.client.post(reverse("workforce_api:mobile_sync_batch"), payload, format="json")
        second_response = self.client.post(reverse("workforce_api:mobile_sync_batch"), payload, format="json")

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        application_id = first_response.data["accepted"][0]["server_application_id"]
        self.assertEqual(second_response.data["accepted"][0]["server_application_id"], application_id)
        self.assertEqual(Application.objects.filter(payload__client_record_id="medical-chw-1").count(), 1)
        application = Application.objects.get(pk=application_id)
        self.assertEqual(application.status, "pending")
        self.assertEqual(application.form_code, "CHW1")
        self.assertEqual(application.payload["office_scope"], "medical")
        self.assertTrue(ApplicationFormResponse.objects.filter(application=application, form_code="CHW1").exists())
        self.assertTrue(AuditLog.objects.filter(action="MOBILE_RECORD_SYNCED", entity_id=str(application.pk)).exists())

    def test_mobile_attachment_upload_links_file_to_pending_application(self):
        self.client.force_authenticate(user=self.medical_registrar)
        sync_response = self.client.post(
            reverse("workforce_api:mobile_sync_batch"),
            {
                "records": [{
                    "client_record_id": "medical-attachment-1",
                    "office_scope": "medical",
                    "form_code": "CHW1",
                    "target_model": "communityhealthworker",
                    "person": {"first_name": "Attachment", "last_name": "Test"},
                }]
            },
            format="json",
        )
        application_id = sync_response.data["accepted"][0]["server_application_id"]
        upload = SimpleUploadedFile("id.txt", b"test document", content_type="text/plain")

        response = self.client.post(
            reverse("workforce_api:mobile_attachment_upload"),
            {
                "client_record_id": "medical-attachment-1",
                "server_application_id": application_id,
                "attachment_id": "attachment-1",
                "document_code": "id_document",
                "sha256": "abc123",
                "file": upload,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201)
        application = Application.objects.get(pk=application_id)
        self.assertEqual(Document.objects.filter(related_object_id=application_id).count(), 1)
        self.assertEqual(application.payload["mobile_uploaded_attachments"][0]["attachment_id"], "attachment-1")
        self.assertTrue(AuditLog.objects.filter(action="MOBILE_ATTACHMENT_UPLOADED", entity_id=str(application.pk)).exists())


class MedicalBoardWorkbookImportTests(TestCase):
    def test_importer_processes_actual_medical_board_chw_sheet_names(self):
        workbook_bytes = _medical_board_chw_workbook_bytes()
        with NamedTemporaryFile(delete=False, suffix=".xlsx") as workbook_file:
            workbook_file.write(workbook_bytes)
            workbook_path = workbook_file.name

        try:
            self.assertTrue(is_medical_board_chw_workbook(workbook_path))
            batch = MedicalBoardWorkbookImporter(workbook_path=workbook_path).import_workbook()
        finally:
            os.unlink(workbook_path)

        self.assertEqual(batch.source_kind, "medical_board_workbook")
        self.assertEqual(batch.status, "completed")
        self.assertEqual(CommunityHealthWorker.objects.count(), 2)
        self.assertEqual(
            PracticingLicenseRecord.objects.filter(
                batch=batch,
                target_model="communityhealthworker",
                record_type="workforce_listing",
            ).count(),
            2,
        )
        self.assertEqual(
            PracticingLicenseRecord.objects.filter(
                batch=batch,
                target_model="communityhealthworker",
                record_type="practicing_license",
            ).count(),
            1,
        )
        self.assertTrue(TrainingInstitution.objects.filter(name="Rumginae").exists())
        self.assertEqual(batch.summary["pending_chw_imported"], 1)
        self.assertEqual(batch.summary["chw_practicing_licences_imported"], 1)
        self.assertTrue(
            batch.sheets.filter(sheet_name="NOT ON DATABASE CHW", status="processed").exists()
        )

    def test_importer_maps_current_chw_layout_and_skips_business_duplicates(self):
        workbook = Workbook()
        chw_sheet = workbook.active
        chw_sheet.title = "CHW"
        chw_sheet.append([
            "LICENSE#",
            "DATE",
            "NAME",
            "SURNAME",
            "DOB",
            "MARITAL STATUS",
            "NATIONALITY",
            "GENDER",
            "PHONE",
            "EMAIL",
            "SCHOOL ADDRESS",
            "Qualifications",
            "APPLY FOR",
            "QUALIFICATION",
        ])
        chw_sheet.append([
            "1",
            "05.09.85",
            "RURI, YEME",
            "",
            "15.02.60",
            "Married",
            "PNG",
            "M",
            "70000001",
            "ruri@example.test",
            "BUNAPAS HEALTH CENTRE BOX 1080, MADANG PROVINCE",
            "APO CERT (GAUBIN) 1976",
            "FULL",
            "CHW",
        ])
        atp_sheet = workbook.create_sheet("ATP DATABASE ONLY")
        atp_sheet.append(["CERT #", "Date", "Name", "SURNAME", "ARCH#", "DATE2", "2017", "RECIEPT"])
        atp_sheet.append(["CERT #", "Date", "Name", "SURNAME", "ARCH#", "DATE", 2017, "RECIEPT"])
        atp_sheet.append(["1", "05.09.85", "RURI, YEME", "", "P#001", "", "05.03.2017 K15", "R0001"])
        output = BytesIO()
        workbook.save(output)

        with NamedTemporaryFile(delete=False, suffix=".xlsx") as workbook_file:
            workbook_file.write(output.getvalue())
            workbook_path = workbook_file.name

        try:
            MedicalBoardWorkbookImporter(workbook_path=workbook_path).import_workbook()
            MedicalBoardWorkbookImporter(workbook_path=workbook_path).import_workbook()
        finally:
            os.unlink(workbook_path)

        chw = CommunityHealthWorker.objects.get(registration_no="CHW-1")
        self.assertEqual(chw.first_name, "Yeme")
        self.assertEqual(chw.last_name, "Ruri")
        self.assertEqual(chw.date_of_birth.isoformat(), "1960-02-15")
        self.assertEqual(chw.gender, "Male")
        self.assertEqual(chw.email, "ruri@example.test")
        self.assertEqual(chw.province, "Madang")
        self.assertEqual(
            PracticingLicenseRecord.objects.filter(
                target_model="communityhealthworker",
                registration_no="CHW-1",
                record_type="workforce_listing",
            ).count(),
            1,
        )
        self.assertEqual(
            PracticingLicenseRecord.objects.filter(
                target_model="communityhealthworker",
                registration_no="CHW-1",
                record_type="practicing_license",
                record_year=2017,
            ).count(),
            1,
        )

    def test_medical_board_bulk_upload_uses_medical_importer(self):
        user = get_user_model().objects.create_user(
            username="medical_import_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        upload = SimpleUploadedFile(
            "medical-board-chw.xlsx",
            _medical_board_chw_workbook_bytes(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.force_login(user)

        response = self.client.post(reverse("import_data"), {"file": upload, "confirmed": "1"})

        self.assertEqual(response.status_code, 302)
        batch = DataImportBatch.objects.get()
        self.assertEqual(batch.source_kind, "medical_board_workbook")
        self.assertEqual(CommunityHealthWorker.objects.count(), 2)
        self.assertFalse(DataImportBatch.objects.filter(source_kind="ndata_workbook").exists())

    def test_medical_board_bulk_upload_requires_confirmation(self):
        user = get_user_model().objects.create_user(
            username="medical_import_unconfirmed",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        upload = SimpleUploadedFile(
            "medical-board-chw.xlsx",
            _medical_board_chw_workbook_bytes(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.force_login(user)

        response = self.client.post(reverse("import_data"), {"file": upload})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Confirm the import before it starts.")
        self.assertFalse(DataImportBatch.objects.exists())
        self.assertFalse(CommunityHealthWorker.objects.exists())


class MedicalBoardLegacyWorkbookImportTests(TestCase):
    def test_legacy_import_aligns_doctor_and_allied_rows_to_medical_board(self):
        with NamedTemporaryFile(delete=False, suffix=".xlsx") as workbook_file:
            workbook_file.write(_medical_board_legacy_workbook_bytes())
            workbook_path = workbook_file.name

        try:
            batch = MedicalBoardLegacyWorkbookImporter(workbook_paths=[workbook_path]).import_workbooks()
        finally:
            os.unlink(workbook_path)

        self.assertEqual(batch.source_kind, "medical_board_workbook")
        self.assertEqual(batch.status, "completed")
        self.assertEqual(MedicalDoctor.objects.count(), 1)
        self.assertEqual(MedicalDoctor.objects.get().specialty, "")
        self.assertEqual(
            PracticingLicenseRecord.objects.filter(batch=batch, target_model="medicaldoctor").count(),
            2,
        )
        self.assertEqual(
            PracticingLicenseRecord.objects.filter(batch=batch, target_model="other", category__icontains="Environmental Health Officer").count(),
            2,
        )
        self.assertFalse(NursingProfessional.objects.exists())
        self.assertFalse(NurseAide.objects.exists())
        self.assertFalse(Midwife.objects.exists())

    def test_medical_board_bulk_upload_accepts_legacy_workbook_without_nursing_import(self):
        user = get_user_model().objects.create_user(
            username="medical_legacy_import_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        upload = SimpleUploadedFile(
            "medical-board-legacy.xlsx",
            _medical_board_legacy_workbook_bytes(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.force_login(user)

        response = self.client.post(reverse("import_data"), {"file": upload, "confirmed": "1"})

        self.assertEqual(response.status_code, 302)
        batch = DataImportBatch.objects.get()
        self.assertEqual(batch.source_kind, "medical_board_workbook")
        self.assertEqual(MedicalDoctor.objects.count(), 1)
        self.assertTrue(PracticingLicenseRecord.objects.filter(target_model="other").exists())
        self.assertFalse(DataImportBatch.objects.filter(source_kind="ndata_workbook").exists())


class MedicalBoardFormTests(TestCase):
    def test_nursing_and_medical_dates_use_calendar_and_accept_day_first_input(self):
        nursing_form = NursingPublicRegistrationForm()
        medical_form = MedicalDoctorPublicRegistrationForm()

        for form, field_names in (
            (nursing_form, ("date_of_birth",)),
            (medical_form, ("license_expiry_date", "date_issued")),
        ):
            for field_name in field_names:
                with self.subTest(form=form.__class__.__name__, field=field_name):
                    field = form.fields[field_name]
                    self.assertEqual(field.widget.input_type, "date")
                    self.assertEqual(field.clean("23-05-1997"), date(1997, 5, 23))

        for field_name in ("date_of_birth", "nationality", "email", "province"):
            with self.subTest(required_field=field_name):
                field = nursing_form.fields[field_name]
                self.assertTrue(field.required)
                self.assertEqual(field.widget.attrs["aria-required"], "true")


class NursingCouncilNC2FormTests(TestCase):
    def test_part_b_matches_paper_registration_details(self):
        form = NC2FullLicenceForm()
        sections = {section["title"]: [field.name for field in section["fields"]] for section in form.section_layout}
        self.assertEqual(sections["Part B: Undergraduate Qualifications"], [
            "qualification_type", "date_started", "date_completed", "institution_attended",
        ])
        self.assertEqual(list(form.fields["qualification_type"].choices), [
            ("diploma", "Diploma General Nursing"), ("bachelor", "Bachelor General Nursing"),
        ])
        self.assertIn("province", sections["Part A: Personal Details"])
        self.assertIn("Part C: Probationary Engagement Details", sections)
        self.assertIn("Part D: Declaration", sections)
        self.assertIn("Part E: Payment Details", sections)
        for obsolete in ("nursing_categories", "employment_status", "qualification_type_1", "pg_institution"):
            self.assertNotIn(obsolete, form.fields)

    def test_nc2b_validates_other_facility_dates_and_fixed_fee(self):
        form = NC2FullLicenceForm(data={
            "facility_type": "other", "date_started": "2026-06-01",
            "date_completed": "2026-05-01", "amount": "119",
        })
        self.assertFalse(form.is_valid())
        for field in ("facility_type_other", "date_completed", "amount"):
            self.assertIn(field, form.errors)

    def test_nc2_date_fields_use_calendar_controls(self):
        form = NC2FullLicenceForm()
        for field_name in (
            "date_of_birth", "date_started", "date_completed",
            "assessment_date", "oath_date", "payment_date",
        ):
            with self.subTest(field=field_name):
                self.assertEqual(form.fields[field_name].widget.input_type, "date")

    def test_nc2_requires_paper_application_and_applicant_e_signature(self):
        form = NC2FullLicenceForm()

        self.assertIn("paper_application", form.fields)
        self.assertTrue(form.fields["paper_application"].required)
        self.assertIn("applicant_attestation", form.fields)
        self.assertIn("applicant_e_signature", form.fields)
        self.assertTrue(form.fields["applicant_e_signature"].required)
        self.assertEqual(form.fields["applicant_e_signature"].label, "Applicant E-signature")
        self.assertNotIn("practitioner_number", form.fields)
        self.assertNotIn("atp_number", form.fields)

    def test_nc2_declaration_checkboxes_render_with_visible_selected_state(self):
        response = self.client.get(reverse("public_nurse_full_license"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="ndoh-declaration-check"', count=2)
        self.assertContains(response, '<span class="ndoh-check-status" aria-hidden="true">Selected</span>', count=2)

    def test_atp_numbers_are_unique_and_sequential_for_new_full_licence_applications(self):
        first = allocate_atp_number(year=2026)
        second = allocate_atp_number(year=2026)

        self.assertRegex(first, r"^ATP-2026-\d{6}$")
        self.assertRegex(second, r"^ATP-2026-\d{6}$")
        self.assertNotEqual(first, second)
        self.assertEqual(int(second.rsplit("-", 1)[1]), int(first.rsplit("-", 1)[1]) + 1)

    def test_nc2_verification_page_and_qr_resolve_from_unique_token(self):
        professional = NursingProfessional.objects.create(
            first_name="Maria",
            last_name="Kalo",
            registration_no="NC2-VERIFY-1",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            form_title="Application for Full Registration and Licence to Practise - PNG",
            atp_number=allocate_atp_number(year=2026),
            paper_application="applications/nursing/full_licence/test-nc2.pdf",
        )

        verification = self.client.get(reverse("application_verification", args=[application.verification_token]))
        qr_response = self.client.get(reverse("application_verification_qr", args=[application.verification_token]))

        self.assertContains(verification, application.atp_number)
        self.assertContains(verification, "Maria Kalo")
        self.assertEqual(qr_response.status_code, 200)
        self.assertEqual(qr_response["Content-Type"], "image/png")

    def test_nc2_approval_requires_explicit_authenticated_reviewer_attestation(self):
        application = Application.objects.create(
            form_code="NC2",
            form_title="Application for Full Registration and Licence to Practise - PNG",
            atp_number=allocate_atp_number(year=2026),
        )
        request = RequestFactory().post("/workforce/approve/1/", {})

        result = approve_nursing_application(
            application,
            request=request,
            enforce_validation=False,
        )

        self.assertFalse(result["approved"])
        self.assertIn("reviewer attestation", result["errors"][0].lower())

    def test_nc2_approval_requires_and_records_reviewer_e_signature(self):
        reviewer = get_user_model().objects.create_user(
            username="nc2.reviewer",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        application = Application.objects.create(
            form_code="NC2",
            form_title="Application for Full Registration and Licence to Practise - PNG",
            atp_number=allocate_atp_number(year=2026),
        )
        missing_signature_request = RequestFactory().post(
            "/workforce/approve/1/",
            {"reviewer_attestation": "on"},
        )

        missing_result = approve_nursing_application(
            application,
            actor=reviewer,
            request=missing_signature_request,
            enforce_validation=False,
        )

        self.assertFalse(missing_result["approved"])
        self.assertIn("reviewer e-signature", missing_result["errors"][0].lower())

        signed_request = RequestFactory().post(
            "/workforce/approve/1/",
            {
                "reviewer_attestation": "on",
                "reviewer_e_signature": "Registrar Jane Kila",
            },
        )
        signed_result = approve_nursing_application(
            application,
            actor=reviewer,
            request=signed_request,
            enforce_validation=False,
        )
        application.refresh_from_db()

        self.assertTrue(signed_result["approved"])
        self.assertEqual(application.reviewer_e_signature, "Registrar Jane Kila")
        self.assertEqual(application.reviewed_by, reviewer)
        self.assertIsNotNone(application.reviewer_attested_at)

    def test_nc2_submission_saves_paper_copy_and_generates_atp_number(self):
        data = {
            "provisional_licence_number": "PROV-NC2-9001",
            "title": "Ms",
            "last_name": "Kalo",
            "first_name": "Maria",
            "date_of_birth": "1997-05-23",
            "marital_status": "single",
            "nationality": "Papua New Guinea",
            "gender": "Female",
            "full_address": "Waigani, Port Moresby",
            "contact_number": "71234567",
            "email_address": "maria.nc2@example.com",
            "province": "National Capital District",
            "qualification_type": "diploma",
            "date_started": "2022-02-01",
            "date_completed": "2025-11-30",
            "institution_attended": "Lae School of Nursing",
            "facility_type": "government",
            "facility_name_address": "Port Moresby General Hospital, Port Moresby",
            "nurse_in_charge": "Jane Kila",
            "supervisor_phone": "3248200",
            "supervisor_email": "supervisor@example.com",
            "amount": "120.00",
            "official_receipt_number": "YELLOW-NC2B-9001",
            "declaration_acceptance": "on",
            "applicant_attestation": "on",
            "applicant_e_signature": "Maria Kalo",
            "assessment_date": "2026-07-30",
            "oath_witness": "Commissioner for Oaths",
            "oath_date": "2026-07-30",
        }
        paper = SimpleUploadedFile("signed-nc2.pdf", b"%PDF-1.4 signed paper nc2", content_type="application/pdf")

        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            form = NC2FullLicenceForm(data=data, files={"paper_application": paper})
            self.assertTrue(form.is_valid(), form.errors.as_json())
            application = form.save()

            self.assertRegex(application.atp_number, r"^ATP-2026-\d{6}$")
            self.assertTrue(application.paper_application.name.endswith(".pdf"))
            self.assertEqual(application.applicant_e_signature, "Maria Kalo")
            self.assertIsNotNone(application.applicant_attested_at)
            self.assertFalse(application.payload.get("practitioner_number"))
            self.assertEqual(application.payload["facility_type"], "government")
            self.assertEqual(application.professional.province, "National Capital District")
            qualification = Qualification.objects.get(object_id=application.object_id, qualification_name="Diploma General Nursing")
            self.assertEqual(qualification.institution_name, "Lae School of Nursing")
            self.assertEqual(qualification.date_completed.isoformat(), "2025-11-30")
            self.assertEqual(Receipt.objects.get(application=application).amount, Decimal("120.00"))
            self.assertTrue(
                application.checklist_items.filter(
                    document_requirement__document_type_code="signed_nc2_application",
                    status="verification_pending",
                ).exists()
            )

    def test_nc6_uses_all_fifteen_paper_competencies_and_required_comments(self):
        form = NC6NursingCompetencyForm()

        competent_fields = [name for name in form.fields if name.endswith("_competent")]
        comment_fields = [name for name in form.fields if name.endswith("_comments")]
        self.assertEqual(len(competent_fields), 15)
        self.assertEqual(len(comment_fields), 15)
        self.assertTrue(all(form.fields[name].required for name in comment_fields))
        self.assertEqual(form.fields["supervisor_date"].widget.input_type, "date")
        self.assertIn("Domain 7: Partnership with Community and Services", {
            section["title"] for section in form.section_layout
        })

    def test_full_registration_checklist_matches_required_document_order(self):
        form = NC2FullRegistrationChecklistForm()
        sections = {section["title"]: [field.name for field in section["fields"]] for section in form.section_layout}
        documents = ["nc2_application_document", "nc6_competency_document", "provisional_registration_certificate", "supervisor_recommendation_letter", "treasury_receipt"]
        self.assertEqual(sections["Required Documents (arrange in this order)"], [name for doc in documents for name in (doc + "_provided", doc)])
        for doc in documents:
            self.assertTrue(form.fields[doc + "_provided"].required)
            self.assertEqual(list(form.fields[doc + "_provided"].choices), [("yes", "Yes"), ("no", "No")])
        self.assertIn("K120.00", form.fields["treasury_receipt_provided"].label)



class MedicalBoardMappedFormTests(TestCase):
    def test_medical_board_chw_form_captures_payment_details_and_creates_a_pending_receipt(self):
        form = MedicalBoardChwRegistrationForm(data={
            "applicant_type": "national",
            "full_name": "Samuel Henao",
            "registration_no": "CHW-1001",
            "community_id": "CHW-COM-1001",
            "date_of_birth": "1990-06-12",
            "gender": "Male",
            "nationality": "Papua New Guinea",
            "contact_number": "70000001",
            "email_address": "samuel.henao@example.com",
            "full_address": "Waigani, Port Moresby",
            "province": "National Capital District",
            "training_level": "Certificate",
            "institution_attended": "Nazarene College of Nursing",
            "institute_name": "Nazarene College of Nursing",
            "program_completed": "Community Health Worker Certificate",
            "date_of_completion": "2012-12-10",
            "employment_status": "full_time",
            "employer_name": "Port Moresby General Hospital",
            "place_of_work": "Community clinic",
            "area_of_employment": "public",
            "duration_of_employment": "3 years",
            "applicant_signature": "Samuel Henao",
            "assessment_date": "2026-08-06",
            "official_receipt_number": "MB-CHW-REC-1001",
            "amount": "75.00",
            "payment_date": "2026-08-05",
            "provincial_treasury_office_payment_made": "NCD Provincial Treasury",
        })

        self.assertTrue(form.is_valid(), form.errors.as_json())
        sections = {
            section["title"]: [field.name for field in section["fields"]]
            for section in form.section_layout
        }
        self.assertEqual(
            sections["Part C: Employment Details"],
            [
                "employment_status", "employer_name", "place_of_work",
                "area_of_employment", "duration_of_employment", "reasons_for_unemployment",
            ],
        )
        self.assertEqual(
            sections["Part E: Payment Details"],
            [
                "official_receipt_number", "amount", "payment_date",
                "provincial_treasury_office_payment_made",
            ],
        )

        application = form.save()
        employment = EmploymentRecord.objects.get(object_id=application.object_id)
        self.assertEqual(employment.employment_status, "full_time")
        self.assertEqual(employment.employer_name, "Port Moresby General Hospital")
        self.assertEqual(employment.place_of_work, "Community clinic")
        receipt = Receipt.objects.get(application=application)
        self.assertEqual(receipt.official_receipt_no, "MB-CHW-REC-1001")
        self.assertEqual(str(receipt.amount), "75.00")
        self.assertEqual(receipt.receipt_date.date().isoformat(), "2026-08-05")
        self.assertEqual(receipt.provincial_treasury_office, "NCD Provincial Treasury")
        self.assertEqual(receipt.status, "pending")

    def test_pdf_mapped_medical_board_forms_validate_and_expose_expected_fields(self):
        profile_data = {
            "applicant_type": "national",
            "date_of_birth": "1985-06-12",
            "gender": "Male",
            "nationality": "Papua New Guinea",
            "contact_number": "70000001",
            "email_address": "applicant@example.com",
            "full_address": "Waigani, Port Moresby",
            "province": "National Capital District",
            "applicant_signature": "Dr Maria Kalo",
            "institution_attended": "University of Papua New Guinea",
            "institute_name": "University of Papua New Guinea",
            "program_completed": "Bachelor of Medicine",
            "date_of_completion": "2010-12-10",
            "employment_status": "full_time",
            "employer_name": "Port Moresby General Hospital",
            "place_of_work": "hospital",
            "registration_no": "MB-1001",
            "licence_number": "MB-LIC-1001",
        }
        facility_data = {
            "facility_owner": "National Department of Health",
            "ownership": "public",
            "facility_level": "district",
            "province": "National Capital District",
            "district": "Port Moresby",
            "physical_address": "Waigani Drive",
            "contact_person": "Maria Kalo",
            "contact_number": "70000002",
            "email_address": "facility@example.com",
            "services_offered": "General clinical services",
            "staffing_summary": "Registered clinical staff available",
            "equipment_and_supplies": "Essential equipment available",
            "infection_control_measures": "Standard infection control procedures",
            "emergency_readiness": "Emergency response plan available",
            "applicant_signature": "Maria Kalo",
        }
        cases = [
            (
                MedicalBoardSpecialistApplicationForm,
                {
                    **profile_data,
                    "full_name": "Dr Maria Kalo",
                    "practitioner_stream": "medical_practitioner",
                    "specialty": "public_health",
                },
                ["specialty", "qualifications_summary", "commissioner_of_oaths"],
            ),
            (
                MedicalBoardRenewalRegistrationForm,
                {
                    **profile_data,
                    "first_name": "Maria",
                    "last_name": "Kalo",
                    "practitioner_no": "MB-P-1001",
                },
                ["application_types", "practitioner_categories", "postgrad_qualification_type_3"],
            ),
            (
                MedicalBoardChwRegistrationForm,
                {
                    **profile_data,
                    "full_name": "Samuel Henao",
                    "registration_no": "CHW-1001",
                    "community_id": "CHW-COM-1001",
                    "training_level": "Certificate",
                },
                ["community_id", "training_level"],
            ),
            (
                MedicalBoardAccreditationChecklistForm,
                {
                    **facility_data,
                    "facility_name": "Central Health Training Institution",
                    "declaration": "on",
                },
                ["accreditation_curriculum_status", "accreditation_head_of_training_institution_comments"],
            ),
            (
                MedicalBoardPrivateHealthFacilityChecklistForm,
                {
                    **facility_data,
                    "facility_name": "Boroko Private Clinic",
                    "ownership": "private",
                    "declaration": "on",
                },
                ["private_health_application_form_status", "private_health_floor_plan_comments"],
            ),
            (
                MedicalBoardTrainingCollegeFacilityForm,
                {
                    **facility_data,
                    "facility_name": "Koki Dental Training Clinic",
                    "applicant_full_name": "Maria Kalo",
                    "applicant_address": "Waigani, Port Moresby",
                    "operation_type": "Dental training clinic",
                    "premises_description": "Standalone clinic with training rooms",
                    "declared_at": "Port Moresby",
                    "oath_witness": "Commissioner of Oaths",
                    "declaration": "on",
                },
                ["hsfc_requirement_formal_application_status", "staff_roster", "registrar_signature"],
            ),
        ]

        for form_class, data, expected_fields in cases:
            with self.subTest(form_code=form_class.form_code):
                form = form_class(data=data)

                self.assertTrue(form.is_valid(), form.errors.as_json())
                for field_name in expected_fields:
                    self.assertIn(field_name, form.fields)
                self.assertGreaterEqual(len(form.section_layout), 4)

    def test_medical_board_submission_records_response_without_nursing_checklist(self):
        form = MedicalBoardSpecialistApplicationForm(data={
            "applicant_type": "national",
            "date_of_birth": "1985-06-12",
            "gender": "Male",
            "nationality": "Papua New Guinea",
            "contact_number": "70000001",
            "email_address": "applicant@example.com",
            "full_address": "Waigani, Port Moresby",
            "province": "National Capital District",
            "applicant_signature": "Dr Maria Kalo",
            "institution_attended": "University of Papua New Guinea",
            "institute_name": "University of Papua New Guinea",
            "program_completed": "Bachelor of Medicine",
            "date_of_completion": "2010-12-10",
            "employment_status": "full_time",
            "employer_name": "Port Moresby General Hospital",
            "place_of_work": "hospital",
            "registration_no": "MB-1001",
            "licence_number": "MB-LIC-1001",
            "full_name": "Dr Maria Kalo",
            "practitioner_stream": "medical_practitioner",
            "specialty": "public_health",
        })
        self.assertTrue(form.is_valid(), form.errors.as_json())

        application = form.save()

        self.assertEqual(application.form_code, "MBSP")
        self.assertEqual(application.pathway, "medical_board")
        self.assertEqual(application.payload["specialty"], "public_health")
        self.assertTrue(ApplicationFormResponse.objects.filter(application=application, form_code="MBSP").exists())
        self.assertFalse(ApplicationChecklistItem.objects.filter(application=application).exists())


class MedicalBoardApplicantRegistrationNavigationTests(TestCase):
    def setUp(self):
        self.user_model = get_user_model()

    def test_medical_board_applicants_see_medical_registration_sidebar_link(self):
        cases = {
            "doctor": "doctor_dashboard",
            "chw": "chw_dashboard",
        }

        for role, dashboard_name in cases.items():
            with self.subTest(role=role):
                user = self.user_model.objects.create_user(
                    username=f"{role}_applicant",
                    password="StrongPass123!",
                    role=role,
                    department="Medical Board",
                )
                self.client.force_login(user)

                response = self.client.get(reverse(dashboard_name))

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'href="{reverse("medical_board_register")}"')
                self.assertContains(response, 'Medical Board Forms')
                self.client.logout()

    def test_medical_board_applicants_are_redirected_from_nursing_form_index(self):
        for role in ("doctor", "chw"):
            with self.subTest(role=role):
                user = self.user_model.objects.create_user(
                    username=f"{role}_redirect",
                    password="StrongPass123!",
                    role=role,
                    department="Medical Board",
                )
                self.client.force_login(user)

                response = self.client.get(reverse("nursing_forms_portal"))

                self.assertRedirects(response, reverse("medical_board_register"), fetch_redirect_response=False)
                self.client.logout()


class AIImportCleanserTests(TestCase):
    def test_local_cleanser_normalizes_row_and_flags_review_items(self):
        result = cleanse_import_row(
            {
                "Full Name": "  maria   test  ",
                "Province": "Morob",
                "Registration No": " rn 100 ",
                "Payment Date": "2050-03-17",
            },
            row_number=1,
            source_label="sample.xlsx",
            scope="nursing",
        )

        self.assertEqual(result["provider"], "local")
        self.assertEqual(result["normalized_row"]["full_name"], "maria test")
        self.assertEqual(result["normalized_row"]["registration_no"], "RN 100")
        self.assertTrue(result["requires_human_review"])
        issue_types = {issue["issue_type"] for issue in result["issues"]}
        self.assertTrue({"province_fuzzy_match", "unknown_province"} & issue_types)
        self.assertIn("future_date", issue_types)


class NursingCouncilWorkflowConfigurationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_nursing_council_configuration()

    def test_configuration_seed_creates_expected_nursing_council_records(self):
        body = RegulatoryBody.objects.get(code=NURSING_COUNCIL_CODE)

        self.assertEqual(ApplicationPathway.objects.filter(regulatory_body=body).count(), 12)
        self.assertEqual(DynamicFormDefinition.objects.filter(regulatory_body=body).count(), 18)
        self.assertEqual(DocumentRequirement.objects.filter(pathway__regulatory_body=body).count(), 62)
        self.assertEqual(FeeSchedule.objects.filter(regulatory_body=body).count(), 10)
        self.assertEqual(DeclarationTemplate.objects.filter(regulatory_body=body).count(), 11)

    def test_public_form_guide_uses_configured_pathways_and_forms(self):
        guide = build_public_form_guide()
        graduate_pathway = "PNG Graduate Nurse Provisional Licence (PNG_NURSE_GRAD_PROV)"

        self.assertIn(graduate_pathway, guide)
        self.assertIn(("NC1", "Application for Provisional Licence to Practice"), guide[graduate_pathway])
        self.assertIn(("G4", "Statement of Competency for Graduate Nurses"), guide[graduate_pathway])
        self.assertIn("Special application forms", guide)
        self.assertIn(
            ("NC9", "Temporary Licence to Practise Criteria for Overseas Nurses Checklist (Revised 2023)"),
            guide["Special application forms"],
        )
        self.assertFalse(any("DECEASED_NOTICE" in pathway for pathway in guide))

    def test_nursing_form_page_explains_usage_and_exposes_read_aloud_hook(self):
        response = self.client.get(reverse("public_form_code_register", args=["NC2"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "How to use this form")
        self.assertContains(response, "Use NC2 to apply for full Nursing Council registration")
        self.assertContains(response, 'data-read-aloud-label="Read form instructions"')
        self.assertContains(response, "Before you start, prepare:")
        self.assertContains(response, "Steps:")

    def test_medical_board_form_page_explains_usage_and_exposes_read_aloud_hook(self):
        response = self.client.get(reverse("medical_board_form_register", args=["MD1"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Back")
        self.assertContains(response, "Dashboard Home")
        self.assertContains(response, "How to use this form")
        self.assertContains(response, "Use MD1 for initial Medical Board practitioner registration")
        self.assertContains(response, 'data-read-aloud-label="Read form instructions"')
        self.assertContains(response, "Before you start, prepare:")
        self.assertContains(response, "Steps:")

    def test_heo_form_page_explains_usage_and_exposes_read_aloud_hook(self):
        response = self.client.get(reverse("medical_board_form_register", args=["HEO1"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Health Extension Officer Registration")
        self.assertContains(response, "Use HEO1 for Health Extension Officer registration")
        self.assertContains(response, "Employment status")
        self.assertContains(response, "Employer name")
        self.assertContains(response, "Place of work / facility")
        self.assertContains(response, 'data-read-aloud-label="Read form instructions"')
        self.assertContains(response, "Before you start, prepare:")
        self.assertContains(response, "Steps:")

    def test_chw_form_page_shows_employment_fields(self):
        response = self.client.get(reverse("medical_board_form_register", args=["CHW1"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Community Health Worker Registration")
        self.assertContains(response, "Employment status")
        self.assertContains(response, "Employer name")
        self.assertContains(response, "Place of work")

    def test_dashboard_workflow_rows_include_full_configured_pathways(self):
        rows = build_nursing_workflow_rows()
        codes = {row["code"] for row in rows}

        self.assertEqual(len(rows), 12)
        self.assertIn("OVERSEAS_TEMP", codes)
        self.assertIn("DECEASED_NOTICE", codes)
        self.assertIn("EMPLOYER_VERIFY", codes)

    def test_renewal_validation_blocks_missing_employment_status(self):
        professional = NursingProfessional.objects.create(
            first_name="Maria",
            last_name="Test",
            gender="Female",
            date_of_birth=date(1990, 1, 1),
            registration_no="RN-TEST-001",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC3",
            pathway="local_nursing_graduate",
            payload={"pathway_code": "PNG_RENEWAL"},
        )

        result = NursingCouncilValidationService(application).validate_for_status("submitted")

        self.assertFalse(result["can_proceed"])
        self.assertIn("Renewal applications must capture employment status.", result["errors"])


    def test_checklist_generator_creates_required_items_from_pathway_config(self):
        professional = NursingProfessional.objects.create(
            first_name="Lina",
            last_name="Graduate",
            gender="Female",
            date_of_birth=date(2001, 2, 3),
            registration_no="GRAD-TEST-001",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC1",
            pathway="local_nursing_graduate",
            payload={"pathway_code": "PNG_NURSE_GRAD_PROV"},
        )

        items = generate_application_checklist(application)
        labels = set(
            ApplicationChecklistItem.objects.filter(application=application).values_list(
                "document_requirement__label",
                flat=True,
            )
        )

        self.assertEqual(len(items), 5)
        self.assertIn("Academic award", labels)
        self.assertIn("G4 competency statement", labels)

    def test_approval_creates_licence_record_and_audit_log(self):
        professional = NursingProfessional.objects.create(
            first_name="Anna",
            last_name="Renewal",
            gender="Female",
            date_of_birth=date(1988, 5, 1),
            registration_no="RN-RENEW-001",
            registration_number="P-RENEW-001",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC3",
            pathway="local_nursing_graduate",
            payload={
                "pathway_code": "PNG_RENEWAL",
                "declaration_acceptance": True,
                "employment_status": "full_time",
                "employer_name": "Public Hospital",
                "facility_name": "Public Hospital",
                "province": "National Capital District",
                "position_title": "Nurse",
                "area_of_employment": "government",
                "start_date": "2026-01-01",
            },
        )
        for item in generate_application_checklist(application):
            item.status = "accepted"
            item.save(update_fields=["status"])
        Receipt.objects.create(
            receipt_number="",
            amount="70.00",
            status="completed",
            application=application,
        )

        result = approve_nursing_application(application)
        application.refresh_from_db()
        professional.refresh_from_db()

        self.assertTrue(result["approved"])
        self.assertEqual(application.status, "approved")
        self.assertEqual(professional.license_expiry_date, date(date.today().year, 12, 31))
        self.assertTrue(PracticingLicenseRecord.objects.filter(source_row=application.pk, record_type="practicing_license").exists())
        self.assertTrue(AuditLog.objects.filter(action="REGISTRAR_APPROVED", entity_id=str(application.pk)).exists())

    def test_full_registration_approval_creates_an_approved_full_licence_record(self):
        """Keep applicant-stage full imports separate from registrar-approved licences."""
        professional = NursingProfessional.objects.create(
            first_name="Lina",
            last_name="Full",
            gender="Female",
            date_of_birth=date(1992, 4, 8),
            registration_no="RN-FULL-APPROVED-001",
            registration_number="P-FULL-APPROVED-001",
            id_document_image="profiles/ids/lina-full.pdf",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            pathway="local_nursing_graduate",
            payload={
                "pathway_code": "PNG_PROV_TO_FULL",
                "provisional_licence_number": "PROV-FULL-APPROVED-001",
                "declaration_acceptance": True,
                "institution_attended": "Test Nursing College",
            },
            paper_application="applications/nursing/full_licence/test-nc2.pdf",
            applicant_e_signature="Lina Full",
        )
        provisional_batch = DataImportBatch.objects.create(
            source_file_name="test nursing provisional registrations.xlsx",
            source_kind="nursing_test",
            status="completed",
        )
        PracticingLicenseRecord.objects.create(
            batch=provisional_batch,
            source_sheet_name="Provisional",
            source_row=1,
            record_type="provisional",
            record_year=date.today().year,
            full_name="Lina Full",
            first_name="Lina",
            last_name="Full",
            registration_no="PROV-FULL-APPROVED-001",
            practitioner_number="",
        )
        for item in generate_application_checklist(application):
            item.status = "accepted"
            item.save(update_fields=["status"])
        assignment = create_supervisor_assignment(
            application=application,
            supervisor_name="Senior Nurse",
        )
        complete_supervisor_competency(
            assignment=assignment,
            result="competent",
            comments="Ready for full registration.",
        )
        Receipt.objects.create(
            receipt_number="FULL-APPROVED-REC-001",
            amount="50.00",
            status="completed",
            application=application,
        )

        result = approve_nursing_application(application)

        self.assertTrue(result["approved"])
        self.assertTrue(
            PracticingLicenseRecord.objects.filter(
                source_row=application.pk,
                record_type="full_approved",
            ).exists()
        )
        self.assertFalse(
            PracticingLicenseRecord.objects.filter(
                source_row=application.pk,
                record_type="full",
            ).exists()
        )

    def test_approved_application_can_issue_official_document_by_mailbox_and_email(self):
        user_model = get_user_model()
        professional = NursingProfessional.objects.create(
            first_name="Issue",
            last_name="Client",
            gender="Female",
            date_of_birth=date(1991, 6, 1),
            registration_no="RN-ISSUE-001",
            registration_number="P-ISSUE-001",
            email="issue.client@example.com",
        )
        professional_ct = ContentType.objects.get_for_model(professional)
        recipient = user_model.objects.create_user(
            username="issue_client",
            email="issue.client@example.com",
            password="pass",
            role="nurse",
            professional_content_type=professional_ct,
            professional_object_id=professional.pk,
            professional_record_status="linked",
        )
        registrar = user_model.objects.create_user(
            username="issue_registrar",
            email="registrar@example.com",
            password="pass",
            role="registrar",
            role_approved=True,
            system_admin_approved=True,
            department="Nursing Council",
        )
        application = Application.objects.create(
            content_type=professional_ct,
            object_id=professional.pk,
            form_code="NC3",
            pathway="local_nursing_graduate",
            payload={
                "pathway_code": "PNG_RENEWAL",
                "declaration_acceptance": True,
                "employment_status": "full_time",
                "employer_name": "Public Hospital",
                "facility_name": "Public Hospital",
                "province": "National Capital District",
                "position_title": "Nurse",
                "area_of_employment": "government",
                "start_date": "2026-01-01",
            },
        )
        for item in generate_application_checklist(application):
            item.status = "accepted"
            item.save(update_fields=["status"])
        Receipt.objects.create(
            receipt_number="ISSUE-REC-001",
            amount="70.00",
            status="completed",
            application=application,
        )
        approve_nursing_application(application, actor=registrar)
        application.refresh_from_db()

        import fitz
        from apps.workforce.services.nc3_certificates import prepare_nc3_certificate

        with TemporaryDirectory() as media_root, override_settings(
            MEDIA_ROOT=media_root,
            PRIVATE_COLLECTION_ROOT=os.path.join(media_root, "private"),
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
            NC3_CERTIFICATE_TEMPLATE_PATH=os.path.join(media_root, "synthetic-background.pdf"),
        ):
            with fitz.open() as template:
                page = template.new_page(width=595, height=842)
                page.insert_text((43, 100), "SYNTHETIC TEST TEMPLATE - NO OFFICIAL SIGNATURE OR SEAL")
                template.save(os.path.join(media_root, "synthetic-background.pdf"))
            application = prepare_nc3_certificate(application, actor=registrar, data={
                "valid_from": "2026-03-01", "valid_until": "2028-03-31",
                "category": "Diploma General Nursing", "professional_title": "Registered Nurse",
                "speciality": "N/A", "authorisation": "on",
            })
            mail.outbox = []
            issued = issue_application_licence_document(
                application,
                issuer=registrar,
                delivery_channel="both",
            )

            self.assertEqual(issued.document_type, "authority_to_practice")
            self.assertEqual(issued.status, "sent")
            self.assertTrue(issued.email_sent)
            self.assertTrue(issued.mailbox_sent)
            self.assertEqual(issued.recipient_user, recipient)
            self.assertEqual(len(mail.outbox), 1)
            self.assertTrue(issued.file.name.endswith(".pdf"))
            self.assertTrue(EnquiryThread.objects.filter(pk=issued.mailbox_thread_id, recipient_user=recipient).exists())
            self.assertTrue(EnquiryMessageAttachment.objects.filter(message__thread=issued.mailbox_thread).exists())
            self.assertTrue(Notification.objects.filter(user=recipient, subject__icontains="Authority to Practice").exists())
            self.assertTrue(IssuedLicenceDocument.objects.filter(pk=issued.pk, practicing_record__record_type="practicing_license").exists())

    def test_public_register_search_returns_safe_fields_only(self):
        NursingProfessional.objects.create(
            first_name="Safe",
            last_name="Search",
            gender="Female",
            date_of_birth=date(1992, 8, 2),
            registration_no="RN-SAFE-001",
            registration_number="PN-SAFE-001",
            email="private@example.com",
            primary_phone="12345",
        )

        rows = search_public_nursing_register(query="Safe")

        self.assertEqual(rows[0]["full_name"], "Safe Search")
        self.assertIn("registration_number", rows[0])
        self.assertNotIn("email", rows[0])
        self.assertNotIn("date_of_birth", rows[0])
        self.assertNotIn("primary_phone", rows[0])

        full_name_rows = search_public_nursing_register(query="Safe Search")
        self.assertEqual(full_name_rows[0]["full_name"], "Safe Search")

    def test_public_register_search_returns_public_safe_imported_records(self):
        nursing_batch = DataImportBatch.objects.create(
            source_file_name="nursing-atp.xlsx",
            source_kind="nursing_license_workbook",
            status="completed",
        )
        medical_batch = DataImportBatch.objects.create(
            source_file_name="medical.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
        )
        PracticingLicenseRecord.objects.create(
            batch=nursing_batch,
            source_sheet_name="ATP RECORD 2026",
            source_row=10,
            record_type="practicing_license",
            target_model="nursingprofessional",
            full_name="Imported Safe",
            first_name="Imported",
            last_name="Safe",
            registration_no="PG 2026",
            practitioner_number="PN-IMPORT",
            record_year=date.today().year,
            category="General Nurse",
            reference_number="PRIVATE-RECEIPT",
        )
        PracticingLicenseRecord.objects.create(
            batch=nursing_batch,
            source_sheet_name="Payments",
            source_row=11,
            record_type="payment",
            target_model="nursingprofessional",
            full_name="Imported Safe",
            first_name="Imported",
            last_name="Safe",
            registration_no="PG 2026",
            practitioner_number="PN-IMPORT",
            record_year=date.today().year,
            category="General Nurse",
            reference_number="PRIVATE-PAYMENT",
        )
        PracticingLicenseRecord.objects.create(
            batch=medical_batch,
            source_sheet_name="Medical",
            source_row=12,
            record_type="practicing_license",
            target_model="medicaldoctor",
            full_name="Imported Safe",
            first_name="Imported",
            last_name="Safe",
            registration_no="MD 2026",
            practitioner_number="MP-IMPORT",
            record_year=date.today().year,
            category="Medical Doctor",
        )

        rows = search_public_nursing_register(query="Imported Safe")

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["full_name"], "Imported Safe")
        self.assertEqual(rows[0]["registration_number"], "PG 2026")
        self.assertEqual(rows[0]["professional_category"], "Registered Nurse")
        self.assertEqual(rows[0]["licence_status"], "Active")
        self.assertNotIn("reference_number", rows[0])
        self.assertNotIn("payment_method", rows[0])
        self.assertNotIn("date_of_birth", rows[0])

    def test_public_register_search_url_renders_html_page_for_browser(self):
        NursingProfessional.objects.create(
            first_name="Safe",
            last_name="Search",
            registration_no="RN-SAFE-HTML",
            registration_number="PN-SAFE-HTML",
            email="private@example.com",
            primary_phone="12345",
        )

        response = self.client.get(reverse("public_nursing_register_search_root"), {"q": "Safe"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response["Content-Type"])
        self.assertContains(response, "PNG Nursing Council Public Register Verification")
        self.assertContains(response, "Safe Search")
        self.assertContains(response, "RN-SAFE-HTML")
        self.assertContains(response, reverse("workforce_map") + "?office=nursing")
        self.assertContains(response, reverse("workforce_map"))
        self.assertNotContains(response, "private@example.com")
        self.assertNotContains(response, "12345")

    def test_public_register_search_url_keeps_json_mode(self):
        NursingProfessional.objects.create(
            first_name="Safe",
            last_name="Json",
            registration_no="RN-SAFE-JSON",
            registration_number="PN-SAFE-JSON",
            email="private-json@example.com",
            primary_phone="67890",
        )

        response = self.client.get(
            reverse("public_nursing_register_search_root"),
            {"q": "Safe", "format": "json"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        payload = response.json()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["results"][0]["full_name"], "Safe Json")
        self.assertNotIn("email", payload["results"][0])
        self.assertNotIn("primary_phone", payload["results"][0])

    def test_public_medical_board_register_search_renders_html_page_for_browser(self):
        MedicalDoctor.objects.create(
            first_name="Public",
            last_name="Doctor",
            registration_no="MD-PUBLIC-001",
            registration_number="MP-PUBLIC-001",
            email="private-medical@example.com",
            primary_phone="77777",
            specialty="General Practice",
            license_expiry_date=date(2030, 1, 1),
        )

        response = self.client.get(reverse("public_medical_board_register_search_root"), {"q": "Public"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response["Content-Type"])
        self.assertContains(response, "PNG Medical Board Public Register Verification")
        self.assertContains(response, "Public Doctor")
        self.assertContains(response, "MD-PUBLIC-001")
        self.assertContains(response, reverse("workforce_map") + "?office=medical")
        self.assertNotContains(response, "private-medical@example.com")
        self.assertNotContains(response, "77777")

    def test_public_medical_board_register_search_keeps_json_mode(self):
        CommunityHealthWorker.objects.create(
            first_name="Public",
            last_name="Chw",
            registration_no="CHW-PUBLIC-001",
            community_id="CHW-COMM-001",
            email="private-chw@example.com",
            primary_phone="88888",
            training_level="Certificate",
        )

        response = self.client.get(
            reverse("public_medical_board_register_search_root"),
            {"q": "Chw", "format": "json"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        payload = response.json()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["results"][0]["full_name"], "Public Chw")
        self.assertNotIn("email", payload["results"][0])
        self.assertNotIn("primary_phone", payload["results"][0])

    def test_medical_board_forms_catalogue_includes_initial_doctor_application(self):
        response = self.client.get(reverse("medical_board_register"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Initial Medical Practitioner Registration")
        self.assertContains(response, reverse("medical_board_form_register", args=["MD1"]))
        self.assertContains(response, "Health Extension Officer Registration")
        self.assertContains(response, reverse("medical_board_form_register", args=["HEO1"]))

    def test_deceased_notification_approval_deactivates_practitioner(self):
        professional = NursingProfessional.objects.create(
            first_name="Late",
            last_name="Practitioner",
            gender="Female",
            date_of_birth=date(1975, 1, 1),
            registration_no="RN-LATE-001",
            is_active=True,
        )
        user = get_user_model().objects.create_user(
            username="late.practitioner",
            password="StrongPass123!",
            role="nurse",
            professional_content_type=ContentType.objects.get_for_model(professional),
            professional_object_id=professional.pk,
            professional_record_status="linked",
        )
        notification = create_deceased_notification(
            actor=None,
            name_at_report="Late Practitioner",
            date_of_death=date(2026, 5, 1),
            registration_number="RN-LATE-001",
        )

        approve_deceased_notification(notification)
        professional.refresh_from_db()
        user.refresh_from_db()

        self.assertFalse(professional.is_active)
        self.assertEqual(professional.license_expiry_date, date(2026, 5, 1))
        self.assertEqual(user.professional_record_status, "deceased")
        self.assertEqual(DeceasedNotification.objects.get(pk=notification.pk).verification_status, "approved")

    def test_employer_verification_returns_safe_snapshot(self):
        NursingProfessional.objects.create(
            first_name="Employer",
            last_name="Visible",
            gender="Female",
            date_of_birth=date(1990, 1, 1),
            registration_no="RN-EMP-001",
            email="hidden@example.com",
        )

        verification = create_employer_verification_request(
            actor=None,
            employer_name="Test Employer",
            registration_number="RN-EMP-001",
        )

        self.assertEqual(verification.status, "verified")
        self.assertEqual(verification.safe_result_json["full_name"], "Employer Visible")
        self.assertNotIn("email", verification.safe_result_json)
        self.assertTrue(EmployerVerificationRequest.objects.filter(pk=verification.pk).exists())

    def test_supervisor_assignment_completion_creates_competency_assessment(self):
        professional = NursingProfessional.objects.create(
            first_name="Competent",
            last_name="Applicant",
            gender="Female",
            date_of_birth=date(1995, 4, 4),
            registration_no="RN-COMP-001",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            pathway="local_nursing_graduate",
            payload={"pathway_code": "PNG_FULL_REG"},
        )

        assignment = create_supervisor_assignment(application=application, supervisor_name="Senior Nurse")
        assessment = complete_supervisor_competency(assignment=assignment, result="competent", comments="Ready for full practice.")
        assignment.refresh_from_db()

        self.assertEqual(assignment.status, "completed")
        self.assertTrue(assessment.is_passed)
        self.assertTrue(SupervisorAssignment.objects.filter(pk=assignment.pk).exists())
        self.assertTrue(CompetencyAssessment.objects.filter(pk=assessment.pk).exists())


class NursingIdentifierSequenceTests(TestCase):
    def test_allocate_registration_identifier_skips_existing_manual_number(self):
        NursingIdentifierSequence.objects.update_or_create(
            sequence_type="registration",
            prefix="GD",
            defaults={"next_number": 68920, "is_active": True},
        )
        batch = DataImportBatch.objects.create(
            source_file_name="manual.xlsx",
            source_kind="nursing_manual",
            status="completed",
        )
        PracticingLicenseRecord.objects.create(
            batch=batch,
            source_sheet_name="Manual",
            source_row=1,
            record_type="full_approved",
            full_name="Existing Nurse",
            registration_no="GD 68920",
        )

        self.assertEqual(
            allocate_nursing_identifier(sequence_type="registration", prefix="GD"),
            "GD 68921",
        )
        self.assertEqual(
            NursingIdentifierSequence.objects.get(sequence_type="registration", prefix="GD").next_number,
            68922,
        )

    def test_ensure_full_licence_identifiers_preserves_manual_values(self):
        professional = NursingProfessional.objects.create(
            first_name="Manual",
            last_name="Nurse",
            gender="Female",
            date_of_birth=date(1990, 1, 1),
            registration_no="GD 120",
            registration_number="PN 42",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            payload={"pathway_code": "PNG_FULL_REG"},
        )

        self.assertEqual(ensure_full_licence_identifiers(application), {})
        professional.refresh_from_db()
        self.assertEqual(professional.registration_no, "GD 120")
        self.assertEqual(professional.registration_number, "PN 42")

    def test_ensure_full_licence_identifiers_allocates_missing_numbers(self):
        NursingIdentifierSequence.objects.update_or_create(
            sequence_type="registration",
            prefix="GD",
            defaults={"next_number": 68920, "is_active": True},
        )
        NursingIdentifierSequence.objects.update_or_create(
            sequence_type="practitioner",
            prefix="PN",
            defaults={"next_number": 1, "is_active": True},
        )
        professional = NursingProfessional.objects.create(
            first_name="New",
            last_name="Nurse",
            gender="Female",
            date_of_birth=date(1995, 2, 2),
            qualification_level="General Nursing",
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            payload={"pathway_code": "PNG_FULL_REG"},
        )

        assigned = ensure_full_licence_identifiers(application)
        professional.refresh_from_db()

        self.assertEqual(assigned["registration_no"], "GD 68920")
        self.assertEqual(assigned["registration_number"], f"NC-PN-{date.today().year}-000001")
        self.assertEqual(professional.registration_no, "GD 68920")
        self.assertEqual(professional.registration_number, f"NC-PN-{date.today().year}-000001")

    def test_unconfirmed_prefix_is_blocked_until_sequence_is_active(self):
        NursingIdentifierSequence.objects.update_or_create(
            sequence_type="registration",
            prefix="PG",
            defaults={"next_number": 44613, "is_active": False},
        )

        with self.assertRaises(NursingIdentifierConfigurationError):
            allocate_nursing_identifier(sequence_type="registration", prefix="PG")


class NursingIdentityAssuranceTests(TestCase):
    def test_high_risk_nc2_identity_review_blocks_until_verified(self):
        professional = NursingProfessional.objects.create(
            first_name="Risk",
            last_name="Applicant",
            gender="Female",
            date_of_birth=date(1997, 3, 3),
        )
        application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            payload={"pathway_code": "PNG_FULL_REG"},
        )

        errors = identity_assurance_errors(application)
        application.refresh_from_db()

        self.assertIn("High-risk identity/fraud review must be resolved", errors[0])
        self.assertEqual(application.identity_verification_status, "manual_review")
        self.assertGreaterEqual(application.identity_risk_score, 70)

        mark_identity_verified(application)
        application.refresh_from_db()

        self.assertEqual(application.identity_verification_status, "verified")
        self.assertEqual(identity_assurance_errors(application), [])

    def test_receipt_reuse_is_high_risk(self):
        professional = NursingProfessional.objects.create(
            first_name="Receipt",
            last_name="Applicant",
            gender="Female",
            date_of_birth=date(1996, 6, 6),
        )
        first_application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            payload={"pathway_code": "PNG_FULL_REG", "provisional_licence_number": "PROV 1"},
        )
        second_application = Application.objects.create(
            content_type=ContentType.objects.get_for_model(professional),
            object_id=professional.pk,
            form_code="NC2",
            payload={
                "pathway_code": "PNG_FULL_REG",
                "provisional_licence_number": "PROV 1",
                "official_receipt_number": "OR-IDENTITY-1",
            },
        )
        Receipt.objects.create(
            receipt_number="RCT-IDENTITY-1",
            official_receipt_no="OR-IDENTITY-1",
            amount="50.00",
            status="completed",
            application=first_application,
        )

        review = build_identity_assurance_review(second_application)

        self.assertIn("receipt_reused", {finding["code"] for finding in review["findings"]})
        self.assertEqual(review["risk_level"], "high")


class MedicalBoardWorkflowConfigurationTests(TestCase):
    def test_configuration_seed_creates_all_governed_medical_board_forms_and_pathways(self):
        first_summary = ensure_medical_board_configuration()
        second_summary = ensure_medical_board_configuration()
        body = RegulatoryBody.objects.get(code=MEDICAL_BOARD_CODE)

        self.assertTrue(body.is_active)
        self.assertEqual(first_summary["pathways"], len(MEDICAL_BOARD_PATHWAY_DEFINITIONS))
        self.assertEqual(second_summary["forms"], len(MEDICAL_BOARD_FORM_DEFINITIONS))
        self.assertEqual(
            ApplicationPathway.objects.filter(regulatory_body=body, active=True).count(),
            len(MEDICAL_BOARD_PATHWAY_DEFINITIONS),
        )
        self.assertEqual(
            DynamicFormDefinition.objects.filter(
                regulatory_body=body,
                version="2026.1",
                active=True,
            ).count(),
            len(MEDICAL_BOARD_FORM_DEFINITIONS),
        )

        paid_pathways = ApplicationPathway.objects.filter(
            regulatory_body=body,
            requires_payment=True,
        )
        self.assertTrue(paid_pathways.exists())
        self.assertTrue(all(pathway.fee_rule_code for pathway in paid_pathways))
        self.assertEqual(FeeSchedule.objects.filter(regulatory_body=body).count(), 0)
