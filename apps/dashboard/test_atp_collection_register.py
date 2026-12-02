from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.workforce.models import ATPLicenceCollectionRegister, AuditLog, DataImportBatch, PracticingLicenseRecord


class ATPCollectionRegisterTests(TestCase):
    def setUp(self):
        self.registrar = get_user_model().objects.create_user(
            username="atp_register_registrar",
            password="StrongPass123!",
            role="registrar",
            department="Nursing Council",
            role_approved=True,
            system_admin_approved=True,
        )
        batch = DataImportBatch.objects.create(
            source_file_name="atp-register.xlsx",
            source_kind="ndata_workbook",
            status="completed",
        )
        self.record = PracticingLicenseRecord.objects.create(
            batch=batch,
            source_sheet_name="ATP RECORD 2026",
            source_row=25,
            record_type="practicing_license",
            target_model="nursingprofessional",
            record_year=2026,
            full_name="Mara Register",
            registration_no="RN-ATP-025",
            workplace_address="Port Moresby General Hospital",
        )

    def test_registrar_can_record_audited_atp_collection_entry(self):
        self.client.force_login(self.registrar)

        response = self.client.post(reverse("atp_collection_register"), {
            "practicing_record": str(self.record.pk),
            "receipt": "",
            "applicant_name": "Mara Register",
            "hospital_clinic_or_institution": "Port Moresby General Hospital",
            "collected_by": "Mara Register",
            "collector_contact_details": "+675 7000 0025",
            "applicant_signature": "Mara Register",
            "date_collected": "2026-08-06",
            "pngnc_office_signature": "Nursing Council Registrar",
            "notes": "ATP collected at the Nursing Council office.",
        })

        self.assertRedirects(response, reverse("atp_collection_register"))
        entry = ATPLicenceCollectionRegister.objects.get(practicing_record=self.record)
        self.assertEqual(entry.register_year, 2026)
        self.assertEqual(entry.entry_number, 1)
        self.assertEqual(entry.date_collected, date(2026, 8, 6))
        self.assertEqual(entry.collected_by, "Mara Register")
        self.assertTrue(AuditLog.objects.filter(
            action="ATP_COLLECTION_REGISTERED",
            entity_type="ATPLicenceCollectionRegister",
            entity_id=str(entry.pk),
        ).exists())

        response = self.client.get(reverse("atp_collection_register"))
        self.assertContains(response, "Authority to Practice Collection Register")
        self.assertContains(response, "ndoh-dark-surface")
        self.assertContains(response, "2026-1")
        self.assertContains(response, "Port Moresby General Hospital")

    def test_atp_record_link_prefills_the_register_entry_form(self):
        self.client.force_login(self.registrar)

        response = self.client.get(
            reverse("atp_collection_register"),
            {"record": self.record.pk},
        )

        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(form.initial["practicing_record"], self.record.pk)
        self.assertEqual(form.initial["applicant_name"], "Mara Register")
        self.assertEqual(form.initial["hospital_clinic_or_institution"], "Port Moresby General Hospital")

    def test_practicing_record_picker_is_limited_searchable_and_renamed(self):
        for index in range(90):
            PracticingLicenseRecord.objects.create(
                batch=self.record.batch,
                source_sheet_name="ATP PICKER",
                source_row=100 + index,
                record_type="practicing_license",
                target_model="nursingprofessional",
                record_year=2026,
                full_name=f"Picker Nurse {index:03d}",
                registration_no=f"RN-PICK-{index:03d}",
                workplace_address="Picker Hospital",
            )
        self.client.force_login(self.registrar)

        response = self.client.get(reverse("atp_collection_register"))

        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        field = form.fields["practicing_record"]
        self.assertEqual(field.label, "Issued ATP / practising licence record")
        self.assertEqual(field.widget.attrs["size"], "8")
        self.assertEqual(field.queryset.count(), 80)
        self.assertTrue(form.record_has_more_results)
        self.assertContains(response, "Find issued ATP record")
        self.assertContains(response, 'data-atp-record-picker="true"')
        self.assertContains(response, "Issued ATP / practising licence record")

        search_response = self.client.get(reverse("atp_collection_register"), {"record_q": "RN-PICK-089"})
        search_form = search_response.context["form"]

        self.assertEqual(search_form.record_total_matches, 1)
        self.assertEqual(list(search_form.fields["practicing_record"].queryset.values_list("registration_no", flat=True)), ["RN-PICK-089"])

    def test_register_post_accepts_selected_record_outside_default_picker_page(self):
        for index in range(85):
            PracticingLicenseRecord.objects.create(
                batch=self.record.batch,
                source_sheet_name="ATP PICKER PAGE",
                source_row=300 + index,
                record_type="practicing_license",
                target_model="nursingprofessional",
                record_year=2027,
                full_name=f"Newer Picker Nurse {index:03d}",
                registration_no=f"RN-NEW-{index:03d}",
                workplace_address="Newer Picker Hospital",
            )
        self.client.force_login(self.registrar)

        response = self.client.post(reverse("atp_collection_register"), {
            "practicing_record": str(self.record.pk),
            "receipt": "",
            "applicant_name": "Mara Register",
            "hospital_clinic_or_institution": "Port Moresby General Hospital",
            "collected_by": "Mara Register",
            "collector_contact_details": "+675 7000 0025",
            "applicant_signature": "Mara Register",
            "date_collected": "2026-08-06",
            "pngnc_office_signature": "Nursing Council Registrar",
            "notes": "ATP collected at the Nursing Council office.",
        })

        self.assertRedirects(response, reverse("atp_collection_register"))
        self.assertTrue(ATPLicenceCollectionRegister.objects.filter(practicing_record=self.record).exists())
