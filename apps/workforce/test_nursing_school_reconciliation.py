from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.dashboard.models import MappedEntity, NursingAnalyticsSnapshot, NursingInstitutionCadreYearMetric, NursingLifecycleFact
from apps.dashboard.reference_breakdown import build_reference_breakdown
from apps.workforce.models import DataImportBatch, NursingProfessional, PracticingLicenseRecord, Qualification, TrainingInstitution
from apps.workforce.services.nursing_school_reference import NURSING_SCHOOLS, match_nursing_school
from apps.workforce.services.reference_normalization import canonical_institution_label


class NursingSchoolReferenceTests(TestCase):
    def test_reference_separates_sixteen_recognised_and_four_private_pending(self):
        cache.clear()
        data = build_reference_breakdown()
        self.assertEqual(data['png_nursing_school_count'], 16)
        self.assertEqual(data['private_pending_school_count'], 4)
        self.assertNotIn('APIASETS School of Nursing', [r['name'] for r in data['nursing_school_rows']])
        self.assertIn('APIASETS School of Nursing', [r['name'] for r in data['private_pending_school_rows']])
        self.assertEqual(sum(s['recognised'] for s in NURSING_SCHOOLS), 16)

    def test_literal_aliases_and_campus_names_are_resolved(self):
        for old, expected in [
            ('Nazerne College of Nursing', 'Nazarene School of Nursing'),
            ('Kundiawa College Of Nursing', 'Kundiawa School of Nursing'),
            ('Highlands Reginal College of Nursing', 'Highlands Regional School of Nursing'),
            ('St Marys SON-Vunapope', 'Divine Word University - Rabaul Campus'),
            ('DWU - St Benedict School of Nursing', 'Divine Word University - Wewak Campus'),
            ('Innovative University of Enga, Sopas campus', 'Innovative University of Enga'),
            ('Bouganiville College of Nursing', 'Bougainville College of Nursing'),
        ]:
            self.assertEqual(canonical_institution_label(old, scope='nursing'), expected)
        self.assertIsNone(match_nursing_school('Divine Word University'))
        self.assertIsNone(match_nursing_school('Sopas - PAU / SON'))
        self.assertIsNone(match_nursing_school('Kundiawa CHW Training College'))
        self.assertIsNone(match_nursing_school("St Mary's SON Chitradurga, India"))
        self.assertEqual(canonical_institution_label('APIASETS CHWTS', scope='medical'), 'APIASETS CHW Training College')


class NursingSchoolReconciliationTests(TestCase):
    def setUp(self):
        self.original = TrainingInstitution.objects.create(name='Nazarene College of Nursing', type='National Institution')
        self.qualification = Qualification.objects.create(institution=self.original, institution_name=self.original.name,
            content_type=ContentType.objects.get_for_model(NursingProfessional), object_id=1, qualification_name='Nursing diploma')
        batch = DataImportBatch.objects.create(source_file_name='schools.xlsx', source_kind='ndata_workbook', status='completed')
        self.nurse = PracticingLicenseRecord.objects.create(batch=batch, record_type='provisional', target_model='nursingprofessional',
            source_sheet_name='Sheet1', source_row=1, full_name='Test Graduate', institution_name='Nazarene College of Nursing', raw_payload={'source': 'unchanged'})
        # Simulate a historical unnormalised row without invoking save hooks.
        PracticingLicenseRecord.objects.filter(pk=self.nurse.pk).update(institution_name='Nazarene College of Nursing')
        self.medical = PracticingLicenseRecord.objects.create(batch=batch, record_type='workforce_listing', target_model='communityhealthworker',
            source_sheet_name='Sheet1', source_row=2, full_name='Test CHW', institution_name='Nazarene College of Nursing')
        self.snapshot = NursingAnalyticsSnapshot.objects.create(source_file_name='snapshot.xlsx', source_file_hash='a'*64, is_active=True)
        self.fact = NursingLifecycleFact.objects.create(snapshot=self.snapshot, record_id='F1', institution='Nazarene College of Nursing',
            lifecycle_stage='Provisional Licence', raw_payload={'institution_raw': 'Nazarene College of Nursing'})
        self.metric = NursingInstitutionCadreYearMetric.objects.create(snapshot=self.snapshot, institution='Nazarene College of Nursing', count=7)

    def run_command(self, directory, apply=False):
        evidence = Path(directory) / 'reference.jpeg'
        evidence.write_bytes(b'user-provided school-list evidence')
        args = ['--evidence-file', str(evidence), '--output-dir', directory]
        if apply:
            args.append('--apply')
        output = StringIO()
        with override_settings(BASE_DIR=Path(directory)):
            call_command('reconcile_nursing_schools', *args, stdout=output)
        return output.getvalue()

    def test_preview_makes_no_database_changes(self):
        with TemporaryDirectory() as directory:
            self.run_command(directory)
        self.assertEqual(TrainingInstitution.objects.count(), 1)
        self.nurse.refresh_from_db()
        self.assertEqual(self.nurse.institution_name, 'Nazarene College of Nursing')

    def test_apply_preserves_sources_and_totals_and_keeps_medical_rows(self):
        with TemporaryDirectory() as directory:
            self.run_command(directory, apply=True)
            self.assertTrue((Path(directory) / 'applied_corrections.csv').exists())
            self.run_command(directory, apply=True)
        self.nurse.refresh_from_db()
        self.fact.refresh_from_db()
        self.metric.refresh_from_db()
        self.medical.refresh_from_db()
        self.original.refresh_from_db()
        self.qualification.refresh_from_db()
        canonical = TrainingInstitution.objects.get(name='Nazarene School of Nursing')
        self.assertEqual(self.nurse.institution_name, canonical.name)
        self.assertEqual(self.fact.institution, canonical.name)
        self.assertEqual(self.fact.raw_payload['institution_raw'], 'Nazarene College of Nursing')
        self.assertEqual(self.nurse.raw_payload['_nursing_school_reconciliation']['institution_name']['original_label'], 'Nazarene College of Nursing')
        self.assertEqual(self.metric.count, 7)
        self.assertEqual(self.metric.institution, canonical.name)
        self.assertEqual(self.medical.institution_name, 'Nazarene College of Nursing')
        self.assertEqual(PracticingLicenseRecord.objects.count(), 2)
        self.assertFalse(self.original.is_active)
        self.assertEqual(self.qualification.institution_id, canonical.pk)
        self.assertEqual(self.qualification.institution_name, canonical.name)
        self.assertEqual(TrainingInstitution.objects.filter(is_active=True).count(), 20)
        self.assertFalse(TrainingInstitution.objects.get(name='APIASETS School of Nursing').source_metadata['higher_education_reference']['recognised'])

    def test_shared_map_linked_to_medical_school_is_not_reclassified(self):
        master = TrainingInstitution.objects.create(name='Apiasets', type='CHW Training School', regulatory_body_name='PNG Medical Board')
        mapped = MappedEntity.objects.create(name='Apiasets', normalized_name='apiasets', entity_type='school', office_scope='shared',
            source_model='TrainingInstitution', source_object_id=str(master.pk))
        with TemporaryDirectory() as directory:
            self.run_command(directory, apply=True)
        master.refresh_from_db()
        mapped.refresh_from_db()
        self.assertEqual(master.name, 'Apiasets')
        self.assertTrue(master.is_active)
        self.assertEqual(mapped.name, 'Apiasets')
        self.assertEqual(mapped.source_object_id, str(master.pk))
