from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.dashboard.assistant_memory import retrieve_assistant_sources
from apps.dashboard.models import (
    AssistantConversation,
    AssistantFeedback,
    AssistantMessage,
    FAQEntry,
)


class MedicalAISafeLearningWorkflowTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.medical_expert = user_model.objects.create_user(
            username='medical-ai-expert',
            password='StrongPass123!',
            role='registrar',
            department='Medical Board',
        )
        self.nursing_registrar = user_model.objects.create_user(
            username='nursing-ai-reviewer',
            password='StrongPass123!',
            role='registrar',
            department='Nursing Council',
        )
        self.conversation = AssistantConversation.objects.create(
            session_id='medical-safe-learning-session',
            assistant_kind='staff_assistant',
            user=self.medical_expert,
            scope='medical',
            role='registrar',
            last_question='What evidence is required for specialist registration?',
        )
        AssistantMessage.objects.create(
            conversation=self.conversation,
            role='user',
            content='What evidence is required for specialist registration?',
        )
        self.answer = AssistantMessage.objects.create(
            conversation=self.conversation,
            role='assistant',
            content='An incomplete answer.',
        )
        self.feedback = AssistantFeedback.objects.create(
            assistant_message=self.answer,
            submitted_by=self.medical_expert,
            rating='needs_review',
            feedback_text='The answer omitted the approved qualification evidence.',
        )

    def test_nursing_staff_cannot_review_medical_board_learning_examples(self):
        self.client.force_login(self.nursing_registrar)
        response = self.client.get(reverse('medical_ai_feedback_review'))
        self.assertEqual(response.status_code, 302)

    @mock.patch('apps.dashboard.views.build_vector_index', return_value={
        'document_count': 1,
        'embedding_model': 'test',
        'vector_backend': 'json',
    })
    def test_expert_redacts_corrects_publishes_and_rebuilds_knowledge(self, rebuild):
        self.client.force_login(self.medical_expert)
        response = self.client.post(
            reverse('medical_ai_feedback_review_detail', args=[self.feedback.pk]),
            {
                'redacted_question': 'What evidence is required for specialist registration?',
                'redacted_feedback': 'The answer omitted approved qualification evidence.',
                'approved_answer': (
                    'Use the approved Medical Board specialist checklist and verify '
                    'the recognised postgraduate qualification before review.'
                ),
                'authoritative_source_label': 'Medical Board specialist registration checklist',
                'authoritative_source_url': 'https://www.health.gov.pg/',
                'reviewer_notes': 'Checked against the current approved checklist.',
                'review_status': 'approved',
                'publish_to_knowledge': 'on',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.feedback.refresh_from_db()
        self.assertTrue(self.feedback.eligible_for_model_evaluation)
        self.assertEqual(self.feedback.reviewed_by, self.medical_expert)
        self.assertIsNotNone(self.feedback.published_faq)
        self.assertIsNotNone(self.feedback.knowledge_published_at)
        self.assertIsNotNone(self.feedback.index_rebuilt_at)
        faq = FAQEntry.objects.get(pk=self.feedback.published_faq_id)
        self.assertEqual(faq.category.office_scope, 'medical')
        self.assertEqual(faq.category.audience, 'staff')
        self.assertEqual(faq.authoritative_source_url, 'https://www.health.gov.pg/')
        rebuild.assert_called_once()

        sources = retrieve_assistant_sources(
            question='What evidence is required for specialist registration?',
            scope='medical',
            public=False,
        )
        self.assertTrue(any(source['url'] == 'https://www.health.gov.pg/' for source in sources))
