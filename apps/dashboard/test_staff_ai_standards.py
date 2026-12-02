from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .staff_ai import build_staff_ai_chat_response, _score_staff_question, staff_ai_question_needs_knowledge_search


@override_settings(AI_ASSISTANT_PROVIDER='local', AI_ASSISTANT_OLLAMA_ENABLED=False, AI_ASSISTANT_LOCALAI_ENABLED=False)
class StandardsAssistantTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='standards-medical', role='registrar', department='Medical Board')

    def test_exact_question_uses_page_evidence_without_model_or_retrieval(self):
        with patch('apps.dashboard.staff_ai.retrieve_assistant_sources') as retrieval, patch('apps.dashboard.staff_ai.maybe_generate_live_staff_response') as model:
            response = build_staff_ai_chat_response(self.user, 'Explain everything in the "Standards and Compliance" Section of the platform', persist=False)
        self.assertEqual(response['title'], 'Standards & Compliance Explained')
        text = ' '.join(response['bullets'])
        for section in ('Live Governance Metrics', 'NHWA Alignment Map', 'PNG Department of Health', 'PNGNC situational analysis', 'Data standards', 'Interoperability blueprint', 'Reference Sources'):
            self.assertIn(section, text)
        self.assertEqual(response['sources'][0]['url'], reverse('platform_standards_alignment'))
        self.assertTrue(response['citations_verified'])
        self.assertFalse(response['model_generated'])
        self.assertNotIn('Missing Data Follow-Up', response['title'])
        retrieval.assert_not_called()
        model.assert_not_called()

    def test_nursing_and_ampersand_variant(self):
        self.user.department = 'Nursing Council'
        self.user.save()
        response = build_staff_ai_chat_response(self.user, 'Explain Standards & Compliance', persist=False)
        self.assertEqual(response['title'], 'Standards & Compliance Explained')
        self.assertFalse(staff_ai_question_needs_knowledge_search('Explain standards alignment'))

    def test_no_match_does_not_select_unrelated_intent(self):
        self.assertEqual(_score_staff_question('Explain quantum entanglement', ('missing data', 'incomplete')), 0)
        response = build_staff_ai_chat_response(self.user, 'Explain quantum entanglement', persist=False)
        self.assertEqual(response['title'], 'More Context Needed')

    def test_missing_data_intent_still_works(self):
        response = build_staff_ai_chat_response(self.user, 'Which missing fields need follow up?', persist=False)
        self.assertEqual(response['title'], 'Scoped Data Quality Review')

    def test_section_request_does_not_bypass_office_boundary(self):
        response = build_staff_ai_chat_response(self.user, 'Standards and Compliance: show Nursing Council NC3 ATP renewal records', persist=False)
        self.assertEqual(response['title'], 'Office Scope Boundary')
