from datetime import date
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase

from apps.workforce.models import EmploymentRecord, NursingProfessional, PostingHistory, Qualification, Facility, TrainingInstitution
from .profile_timeline import build_profile_timeline, duration_label


class ProfileTimelineTests(TestCase):
    def setUp(self):
        self.professional = NursingProfessional.objects.create(first_name="Test", last_name="Nurse")
        self.user = get_user_model().objects.create_user(username="timeline", professional_record_status="linked",
            professional_content_type=ContentType.objects.get_for_model(self.professional), professional_object_id=self.professional.pk)
        self.relation = dict(content_type=self.user.professional_content_type, object_id=self.professional.pk)

    def test_profile_places_timeline_after_summary(self):
        from .views import user_profile
        request = RequestFactory().get('/accounts/profile/')
        request.user = self.user
        response = user_profile(request)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertLess(html.index('id="profile-summary"'), html.index('id="professional-timeline"'))
        self.assertLess(html.index('id="professional-timeline"'), html.index('id="contact-preferences"'))

    def test_work_education_duration_and_maps(self):
        EmploymentRecord.objects.create(**self.relation, employer_name="Alotau Hospital", position_title="Nurse",
            start_date=date(2020, 2, 15), is_current=True)
        institution = TrainingInstitution.objects.create(name="Nursing College", location_name="Lae", country="Papua New Guinea")
        Qualification.objects.create(**self.relation, institution=institution, qualification_name="Diploma in Nursing",
            date_started=date(2016, 2, 1), date_completed=date(2019, 2, 1))
        entries = build_profile_timeline(self.user, date(2026, 9, 24))
        self.assertEqual([e["kind"] for e in entries], ["work", "education"])
        self.assertEqual(entries[0]["duration"], "6 years, 7 months")
        self.assertIn("Present", entries[0]["period"])
        self.assertEqual(entries[1]["duration"], "3 years")
        self.assertEqual(parse_qs(urlparse(entries[1]["maps_url"]).query)["query"], ["Nursing College, Lae, Papua New Guinea"])

    def test_end_date_overrides_current_flag_and_deduplicates_postings(self):
        facility = Facility.objects.create(name="Hospital", type="hospital", ownership="public")
        dates = dict(start_date=date(2020, 1, 1), end_date=date(2022, 1, 1), is_current=True)
        EmploymentRecord.objects.create(**self.relation, facility=facility, position_title="Nurse", **dates)
        PostingHistory.objects.create(**self.relation, facility=facility, position_title="Nurse", **dates)
        entries = build_profile_timeline(self.user)
        self.assertEqual(len(entries), 1)
        self.assertFalse(entries[0]["current"])
        self.assertEqual(entries[0]["duration"], "2 years")

    def test_private_link_and_review_status(self):
        EmploymentRecord.objects.create(**self.relation, employer_name="Visible", review_status="accepted")
        EmploymentRecord.objects.create(**self.relation, employer_name="Rejected", review_status="rejected")
        EmploymentRecord.objects.create(**self.relation, employer_name="Staged", review_status="staged")
        other = NursingProfessional.objects.create(first_name="Other", last_name="Nurse")
        EmploymentRecord.objects.create(content_type=self.user.professional_content_type, object_id=other.pk, employer_name="Private")
        self.assertEqual([e["name"] for e in build_profile_timeline(self.user)], ["Visible"])
        self.user.professional_record_status = "pending"
        self.assertEqual(build_profile_timeline(self.user), [])

    def test_missing_dates_and_personal_workplace_do_not_invent_duration(self):
        self.user.workplace_name = "My Clinic"
        self.user.job_title = "Nurse"
        entries = build_profile_timeline(self.user)
        self.assertEqual(entries[0]["duration"], "")
        self.assertIn("dates not provided", entries[0]["source"])
        self.assertEqual(duration_label(date(2026, 1, 1), date(2025, 1, 1)), "")
        self.assertEqual(duration_label(date(2024, 2, 29), date(2025, 2, 28)), "11 months")

    def test_timeline_html_escapes_names_and_opens_maps_in_new_tab(self):
        self.user.workplace_name = '<script>alert(1)</script>'
        html = render_to_string("accounts/partials/profile_timeline.html", {"profile_timeline": build_profile_timeline(self.user)})
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('rel="noopener noreferrer"', html)
