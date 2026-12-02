from tempfile import TemporaryDirectory
from django.test import SimpleTestCase, TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from .forms import NC2FullRegistrationChecklistForm
from .models import ProfessionalDocument


def checklist_data():
    data=dict(full_name="Maria Kalo", organisation_name="Port Moresby General Hospital", place_of_work="Medical Ward",
        contact_number="71234567", email_address="maria.checklist@example.com", checklist_date="2026-10-27", declaration_acceptance="on")
    for name, _, _ in NC2FullRegistrationChecklistForm.criteria:
        data[name + "_provided"]="no"
    return data


class ChecklistValidationTests(SimpleTestCase):
    def test_revised_fields_and_fee(self):
        form=NC2FullRegistrationChecklistForm(data=checklist_data())
        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertIn("K120.00", form.fields["treasury_receipt_provided"].label)
        self.assertIn("K70.00", form.fields["treasury_receipt_provided"].help_text)
        for obsolete in ("gender", "date_of_birth", "postal_address", "receiving_officer", "authorised_by_registrar"):
            self.assertNotIn(obsolete, form.fields)

    def test_yes_requires_attachment_and_all_criteria_need_answer(self):
        data=checklist_data(); data["nc2_application_document_provided"]="yes"; del data["treasury_receipt_provided"]
        form=NC2FullRegistrationChecklistForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("nc2_application_document", form.errors)
        self.assertIn("treasury_receipt_provided", form.errors)


class ChecklistSubmissionTests(TestCase):
    def test_submission_preserves_responses_and_all_documents(self):
        data=checklist_data(); files={}
        for name, _, _ in NC2FullRegistrationChecklistForm.criteria:
            data[name+"_provided"]="yes"
            files[name]=SimpleUploadedFile(name+'.pdf', b'%PDF-1.4 checklist evidence', content_type='application/pdf')
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            form=NC2FullRegistrationChecklistForm(data=data, files=files)
            self.assertTrue(form.is_valid(), form.errors.as_json())
            application=form.save()
            self.assertEqual(application.form_code, "NC2C")
            self.assertEqual(application.payload["treasury_receipt_provided"], "yes")
            self.assertEqual(application.professional.primary_phone, "71234567")
            self.assertEqual(ProfessionalDocument.objects.filter(content_type=application.content_type, object_id=application.object_id).count(), 5)
