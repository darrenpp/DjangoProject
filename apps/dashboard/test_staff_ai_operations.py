import json

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.common.models import DuplicateReviewQueue
from apps.dashboard.models import AIAssistantActionRequest
from apps.dashboard.staff_ai import build_staff_ai_chat_response, staff_ai_question_needs_knowledge_search
from apps.workforce.models import AuditLog, DataImportBatch, MissingDataReview, PracticingLicenseRecord


@override_settings(
    AI_ASSISTANT_PROVIDER="local",
    AI_ASSISTANT_OLLAMA_ENABLED=False,
    AI_ASSISTANT_LOCALAI_ENABLED=False,
    AI_ASSISTANT_GOOGLE_ADK_ENABLED=False,
)
class StaffAIOperationDraftTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        user_model = get_user_model()
        self.nursing_user = user_model.objects.create_user(
            username="staff.ai.nursing.operations",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
        )
        self.medical_user = user_model.objects.create_user(
            username="staff.ai.medical.operations",
            password="StrongPass123!",
            role="registrar",
            department="Medical Board",
        )
        self.nursing_reviewer = user_model.objects.create_user(
            username="staff.ai.nursing.reviewer",
            password="StrongPass123!",
            role="reviewer",
            department="Nursing Council",
        )
        self.admin_user = user_model.objects.create_user(
            username="staff.ai.admin.operations",
            password="StrongPass123!",
            role="admin",
            is_staff=True,
            is_superuser=True,
        )
        nursing_batch = DataImportBatch.objects.create(
            source_file_name="nursing-operations.xlsx",
            source_kind="ndata_workbook",
            status="completed",
        )
        medical_batch = DataImportBatch.objects.create(
            source_file_name="medical-operations.xlsx",
            source_kind="medical_board_workbook",
            status="completed",
        )
        self.nursing_record = PracticingLicenseRecord.objects.create(
            batch=nursing_batch,
            record_type="provisional",
            target_model="nursingprofessional",
            source_sheet_name="PROVISIONAL",
            source_row=10,
            record_year=2025,
            full_name="Nina Nursing",
            registration_no="NC-OPER-1",
        )
        self.spaced_registration_record = PracticingLicenseRecord.objects.create(
            batch=nursing_batch,
            record_type="provisional",
            target_model="nursingprofessional",
            source_sheet_name="PROVISIONAL",
            source_row=12,
            record_year=2025,
            full_name="Grace Spaced Identifier",
            registration_no="GD 4002",
        )
        self.medical_record = PracticingLicenseRecord.objects.create(
            batch=medical_batch,
            record_type="provisional",
            target_model="medicaldoctor",
            source_sheet_name="PROVISIONAL",
            source_row=11,
            record_year=2025,
            full_name="Milo Medical",
            registration_no="MB-OPER-1",
        )
        record_type = ContentType.objects.get_for_model(PracticingLicenseRecord)
        MissingDataReview.objects.create(
            content_type=record_type,
            object_id=self.nursing_record.pk,
            full_name="Nina Nursing",
            registration_no="NC-OPER-1",
            professional_type="Practicing License Record",
            missing_fields=["Province", "Issued date"],
            missing_count=2,
            severity="high",
        )
        MissingDataReview.objects.create(
            content_type=record_type,
            object_id=self.medical_record.pk,
            full_name="Milo Medical",
            registration_no="MB-OPER-1",
            professional_type="Practicing License Record",
            missing_fields=["Email"],
            missing_count=1,
            severity="low",
        )
        DuplicateReviewQueue.objects.create(
            content_type=record_type,
            object_id=self.nursing_record.pk,
            suspected_duplicate={"target_model": "nursingprofessional"},
            similarity_score=0.94,
        )
        DuplicateReviewQueue.objects.create(
            content_type=record_type,
            object_id=self.medical_record.pk,
            suspected_duplicate={"target_model": "medicaldoctor"},
            similarity_score=0.95,
        )

    def test_data_quality_agent_returns_aggregate_nursing_scope_only(self):
        question = "Show the data quality and duplicate review summary."

        response = build_staff_ai_chat_response(self.nursing_user, question, persist=False)

        self.assertEqual(response["title"], "Scoped Data Quality Review")
        self.assertFalse(response["model_generated"])
        self.assertFalse(staff_ai_question_needs_knowledge_search(question))
        summary = response["data_quality_summary"]
        self.assertEqual(summary["scope"], "nursing")
        self.assertEqual(summary["open_missing_reviews"], 1)
        self.assertEqual(summary["pending_duplicate_reviews"], 1)
        self.assertEqual(summary["missing_by_severity"]["high"], 1)
        self.assertNotIn("Nina Nursing", str(summary))
        self.assertNotIn("Milo Medical", str(response))
        self.assertEqual(response["action_draft"]["action_type"], "task_routing")

    def test_licence_update_draft_is_scoped_and_does_not_update_record(self):
        question = "Prepare a licence update draft for NC-OPER-1 to ATP."

        response = build_staff_ai_chat_response(self.nursing_user, question, persist=False)

        self.assertEqual(response["title"], "Licence Update Draft Ready for Staff Review")
        self.assertFalse(response["model_generated"])
        self.assertFalse(staff_ai_question_needs_knowledge_search(question))
        draft = response["action_draft"]
        self.assertEqual(draft["action_type"], "licence_update")
        self.assertEqual(draft["record_id"], self.nursing_record.pk)
        self.assertEqual(draft["proposed_record_type"], "practicing_license")
        contract_tools = {
            tool["name"]: tool
            for tool in response["regulatory_ai_route"]["allowed_tools"]
        }
        self.assertFalse(contract_tools["prepare_licence_update_draft"]["read_only"])
        self.assertTrue(contract_tools["prepare_licence_update_draft"]["approval_queue_only"])
        self.assertTrue(contract_tools["prepare_licence_update_draft"]["human_approval_required"])
        self.nursing_record.refresh_from_db()
        self.assertEqual(self.nursing_record.record_type, "provisional")

    def test_licence_update_draft_accepts_space_separated_licence_number(self):
        response = build_staff_ai_chat_response(
            self.nursing_user,
            "For Nursing Council, prepare an ATP eligibility review draft for GD 4002. Do not change the record.",
            persist=False,
        )

        self.assertEqual(response["title"], "Licence Update Draft Ready for Staff Review")
        self.assertEqual(response["action_draft"]["record_id"], self.spaced_registration_record.pk)
        self.assertEqual(response["action_draft"]["proposed_record_type"], "practicing_license")
        self.spaced_registration_record.refresh_from_db()
        self.assertEqual(self.spaced_registration_record.record_type, "provisional")

    def test_staff_ai_chat_exposes_a_view_draft_control(self):
        self.client.force_login(self.nursing_user)

        response = self.client.get(reverse("staff_ai_assistant"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="staff-ai-draft-modal"')
        self.assertContains(response, 'data-staff-ai-view-draft')
        self.assertContains(response, 'function viewActionDraft(button)')

    def test_staff_can_submit_draft_then_admin_approval_does_not_change_record(self):
        self.client.force_login(self.nursing_user)
        create_url = reverse("staff_ai_action_request_create")
        create_response = self.client.post(
            create_url,
            data=json.dumps({
                "action_type": "licence_update",
                "record_id": self.nursing_record.pk,
                "proposed_record_type": "full_approved",
            }),
            content_type="application/json",
        )

        self.assertEqual(create_response.status_code, 201)
        item = AIAssistantActionRequest.objects.get()
        self.assertEqual(item.status, AIAssistantActionRequest.STATUS_SUBMITTED)
        self.assertEqual(item.practicing_record, self.nursing_record)
        self.assertEqual(item.action_payload["proposed_record_type"], "full_approved")
        self.assertTrue(AuditLog.objects.filter(
            action="AI_ACTION_REQUEST_SUBMITTED",
            entity_type="AIAssistantActionRequest",
            entity_id=str(item.pk),
            actor=self.nursing_user,
        ).exists())

        self.client.force_login(self.admin_user)
        approval_response = self.client.post(
            reverse("staff_ai_action_request_review", args=[item.pk]),
            {"action": "approved", "reviewer_notes": "Evidence reviewed by registrar."},
        )

        self.assertRedirects(approval_response, reverse("staff_ai_action_request_queue"))
        item.refresh_from_db()
        self.nursing_record.refresh_from_db()
        self.assertEqual(item.status, AIAssistantActionRequest.STATUS_APPROVED)
        self.assertEqual(self.nursing_record.record_type, "provisional")
        self.assertTrue(AuditLog.objects.filter(
            action="AI_ACTION_REQUEST_APPROVED",
            entity_type="AIAssistantActionRequest",
            entity_id=str(item.pk),
            actor=self.admin_user,
        ).exists())

        queue_response = self.client.get(reverse("staff_ai_action_request_queue"))
        self.assertContains(queue_response, "Approval boundary")
        self.assertContains(
            queue_response,
            reverse("record_update", args=["practicinglicenserecord", self.nursing_record.pk]),
        )

    def test_task_and_report_drafts_use_the_approval_queue(self):
        task_response = build_staff_ai_chat_response(
            self.nursing_user,
            "Route a task for data quality review.",
            persist=False,
        )
        report_response = build_staff_ai_chat_response(
            self.nursing_user,
            "Prepare a monthly analytics report draft.",
            persist=False,
        )

        self.assertEqual(task_response["action_draft"]["action_type"], "task_routing")
        self.assertEqual(task_response["action_draft"]["route"], "data_quality")
        self.assertEqual(report_response["action_draft"]["action_type"], "report_draft")
        self.assertEqual(report_response["action_draft"]["report_key"], "monthly_analytics")

        self.client.force_login(self.nursing_reviewer)
        response = self.client.post(
            reverse("staff_ai_action_request_create"),
            data=json.dumps({
                "action_type": "report_draft",
                "report_key": "monthly_analytics",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        item = AIAssistantActionRequest.objects.get()
        self.assertEqual(item.action_type, "report_draft")
        self.assertEqual(item.action_payload["report_key"], "monthly_analytics")

    def test_medical_staff_cannot_submit_a_nursing_licence_draft(self):
        self.client.force_login(self.medical_user)

        response = self.client.post(
            reverse("staff_ai_action_request_create"),
            data=json.dumps({
                "action_type": "licence_update",
                "record_id": self.nursing_record.pk,
                "proposed_record_type": "full_approved",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(AIAssistantActionRequest.objects.exists())
