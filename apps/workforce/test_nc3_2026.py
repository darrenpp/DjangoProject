from django.test import TestCase, SimpleTestCase
from django.contrib.contenttypes.models import ContentType
from .forms import NC3RenewalLicenceForm
from .models import Qualification, EmploymentRecord


def renewal_data():
    return dict(provisional_licence_number="NC3-2026-TEST-01", title="Ms", first_name="Maria", last_name="Kalo",
        date_of_birth="1990-01-01", marital_status="single", nationality="Papua New Guinea", gender="Female",
        full_address="Waigani, Port Moresby", contact_number="71234567", email_address="maria.renewal@example.com",
        declaration_acceptance="on", province="National Capital District", qualification_type="diploma", institution_attended="Lae School of Nursing",
        year_started="2008", year_completed="2011", registration_category="registered_nurse", employment_status="unemployed",
        reasons_for_unemployment="Currently seeking a nursing position", applicant_signature="Maria Kalo", assessment_date="2026-10-26")


class NC3LayoutTests(SimpleTestCase):
    def test_updated_sections_and_three_qualification_entries(self):
        form = NC3RenewalLicenceForm()
        self.assertEqual(len(form.section_layout), 8)
        self.assertEqual([section["title"][5] for section in form.section_layout], list("ABCDEFGH"))
        self.assertEqual(form.section_layout[6]["fields"], [])
        self.assertEqual([field.name for field in form.section_layout[7]["fields"]], ["applicant_signature", "assessment_date", "declaration_acceptance"])

        self.assertIn("Primary Nursing Qualification", form.section_layout[1]["title"])
        self.assertEqual(len(form.fields["registration_category"].choices), 3)
        for i in range(1, 4):
            self.assertIn(f"pg_institution_{i}", form.fields)
        for removed in ("full_name", "nursing_categories", "amount", "officer_receiving", "atp_number", "practitioner_number"):
            self.assertNotIn(removed, form.fields)
        form = NC3RenewalLicenceForm(data=renewal_data())
        self.assertTrue(form.is_valid(), form.errors.as_json())

    def test_invalid_years_and_conditional_details(self):
        data = renewal_data()
        data.update(year_completed="2007", marital_status="other", employment_status="other", qualification_type_2="Diploma")
        form = NC3RenewalLicenceForm(data=data)
        self.assertFalse(form.is_valid())
        for field in ("year_completed", "marital_status_other", "employment_status_other", "program_title_2"):
            self.assertIn(field, form.errors)

    def test_registration_category_allows_exactly_one_choice(self):
        data = renewal_data()
        data["registration_category"] = ["registered_nurse", "nurse_aide"]
        form = NC3RenewalLicenceForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("registration_category", form.errors)


class NC3SaveTests(TestCase):
    def test_renewal_saves_primary_and_all_additional_qualifications(self):
        data = renewal_data()
        data.update(nursing_specialities=["critical_care"], critical_care_areas=["icu"])
        for i in range(1, 4):
            data.update({f"qualification_type_{i}": "Diploma", f"program_title_{i}": f"Postgraduate Nursing {i}",
                f"pg_date_started_{i}": "2015-01-01", f"pg_date_completed_{i}": "2016-01-01",
                f"pg_institution_{i}": "University of Papua New Guinea", f"country_{i}": "Papua New Guinea"})
        form = NC3RenewalLicenceForm(data=data)
        self.assertTrue(form.is_valid(), form.errors.as_json())
        application = form.save()
        self.assertEqual(application.payload["critical_care_areas"], ["icu"])
        self.assertEqual(application.payload["year_started"], 2008)
        qualifications = Qualification.objects.filter(content_type=application.content_type, object_id=application.object_id)
        self.assertEqual(qualifications.count(), 4)
        self.assertEqual(qualifications.get(qualification_name="Diploma General Nursing").completion_year, 2011)
        self.assertEqual(application.professional.province, "National Capital District")
        self.assertFalse(application.receipt_set.exists())
