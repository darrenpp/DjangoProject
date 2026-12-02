"""Apply explicit nursing-school aliases with a reversible record of every edit."""
import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path
import shutil

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from apps.dashboard.models import (
    MappedEntity, MappedEntityAlias, NursingInstitutionAlias,
    NursingInstitutionCadreYearMetric, NursingLifecycleFact,
)
from apps.dashboard.nursing_analytics_import import normalize_name_key
from apps.dashboard.report_freshness import mark_report_data_changed
from apps.workforce.models import (
    AuditLog, CredentialVerification, HealthStudent, NursingScreeningCase,
    PracticingLicenseRecord, Qualification, TrainingInstitution,
)
from apps.workforce.services.institution_classification import is_overseas_institution
from apps.workforce.services.nursing_school_reference import NURSING_SCHOOLS, SOURCE_REFERENCE, match_nursing_school

NURSING_TARGETS = ['nursingprofessional', 'midwife', 'nurseaide', 'healthstudent']


class Command(BaseCommand):
    help = 'Reconcile the supplied nursing-school list. Preview by default; --apply writes backed-up, audited changes.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--evidence-file', required=True)
        parser.add_argument('--output-dir', required=True)

    def handle(self, *args, **options):
        self.apply = options['apply']
        evidence = Path(options['evidence_file']).resolve()
        if not evidence.is_file():
            raise CommandError('The supplied reference image is missing.')
        digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
        self.provenance = {'reference': SOURCE_REFERENCE, 'evidence_sha256': digest}
        self.output = Path(options['output_dir']).resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.changes = []
        self.summary = Counter()
        self.backup = None
        stamp = timezone.now().strftime('%Y%m%dT%H%M%S%fZ')
        if self.apply:
            private = Path(settings.BASE_DIR) / 'private_collections/nursing_school_reconciliation' / stamp
            private.mkdir(parents=True, exist_ok=False)
            evidence_dir = private.parent / 'evidence'
            evidence_dir.mkdir(exist_ok=True)
            retained = evidence_dir / (digest + evidence.suffix.lower())
            if not retained.exists():
                shutil.copy2(evidence, retained)
            self.provenance['retained_evidence'] = str(retained)
            self.backup_path = private / 'before_changes.jsonl.gz'
            self.backup = gzip.open(self.backup_path, 'wt', encoding='utf-8')
        try:
            with transaction.atomic():
                before = (PracticingLicenseRecord.objects.count(), NursingLifecycleFact.objects.count(),
                          NursingInstitutionCadreYearMetric.objects.aggregate(n=Sum('count'))['n'])
                targets = self._masters()
                self._labels(PracticingLicenseRecord.objects.filter(target_model__in=NURSING_TARGETS).exclude(batch__source_kind='medical_board_workbook'), 'institution_name')
                self._labels(NursingLifecycleFact.objects.all(), 'institution')
                self._labels(NursingInstitutionCadreYearMetric.objects.all(), 'institution')
                self._labels(NursingScreeningCase.objects.all(), 'institution')
                self._labels(Qualification.objects.filter(content_type__model__in=NURSING_TARGETS), 'institution_name')
                self._labels(CredentialVerification.objects.filter(content_type__model__in=NURSING_TARGETS), 'issuing_institution')
                self._snapshot_aliases(targets)
                self._maps(targets)
                self._unmatched()
                if self.apply:
                    after = (PracticingLicenseRecord.objects.count(), NursingLifecycleFact.objects.count(),
                             NursingInstitutionCadreYearMetric.objects.aggregate(n=Sum('count'))['n'])
                    if before != after:
                        raise CommandError('Reconciliation changed record counts or metric totals; transaction rolled back.')
                    if self.summary:
                        AuditLog.objects.create(action='NURSING_SCHOOLS_RECONCILED', entity_type='NursingSchoolReference',
                            entity_id=digest[:64], old_values_json={'backup': str(self.backup_path)},
                            new_values_json={'provenance': self.provenance, 'summary': dict(self.summary),
                                             'recognised': 16, 'private_pending': 4})
            if self.apply and self.summary:
                cache.delete('dashboard_reference_breakdown_v4')
                mark_report_data_changed(scope='nursing', reason='Nursing-school names and supplied recognition list reconciled', source_label='reconcile_nursing_schools')
        finally:
            if self.backup:
                self.backup.close()
        path = self.output / ('applied_corrections.csv' if self.apply else 'preview_corrections.csv')
        with path.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['Model', 'Previous label', 'Corrected label', 'Records', 'Source'])
            writer.writerows((*row, SOURCE_REFERENCE) for row in self.changes)
        self.stdout.write(json.dumps({'mode': 'applied' if self.apply else 'preview', 'summary': dict(self.summary), 'corrections': str(path),
                                     'backup': str(self.backup_path) if self.apply else None}))

    def _write(self, obj, changes):
        changes = {k: v for k, v in changes.items() if getattr(obj, k) != v}
        if not changes:
            return False
        if self.apply:
            before = {k: getattr(obj, k) for k in changes}
            self.backup.write(json.dumps({'model': obj._meta.label, 'pk': obj.pk, 'before': before}, cls=DjangoJSONEncoder) + '\n')
            type(obj).objects.filter(pk=obj.pk).update(**changes)
        self.summary[obj._meta.label] += 1
        return True

    @staticmethod
    def _is_nursing_master(obj):
        descriptor = (obj.type + ' ' + obj.regulatory_body_name).lower()
        return ('chw' not in descriptor and 'medical board' not in descriptor
                and not is_overseas_institution(obj.name, obj.type)
                and (not obj.country or obj.country.lower() in {'png', 'papua new guinea'}))

    def _masters(self):
        original = list(TrainingInstitution.objects.order_by('pk'))
        targets = {}
        for school in NURSING_SCHOOLS:
            target = next((obj for obj in original if obj.name == school['name']), None)
            if target and not self._is_nursing_master(target):
                raise CommandError(f'Conflicting master scope for {school["name"]}; resolve before applying.')
            if target is None:
                self.summary['master_records_created'] += 1
                self.changes.append(['workforce.TrainingInstitution', '(new reference)', school['name'], 1])
                if self.apply:
                    target = TrainingInstitution.objects.create(name=school['name'])
                    self.backup.write(json.dumps({'model': target._meta.label, 'created_pk': target.pk}) + '\n')
            targets[school['name']] = target
            if target:
                metadata = dict(target.source_metadata or {})
                metadata['higher_education_reference'] = {**self.provenance, 'source_row': school['number'],
                    'source_name': school['source_name'], 'recognised': school['recognised'],
                    'status': school['status'], 'gazette_number': None, 'gazette_date': None}
                institution_type = ('University Campus' if 'Campus' in school['name'] else 'University') if 'University' in school['name'] else ('College' if 'College' in school['name'] else 'Nursing School')
                changes = {'type': institution_type, 'regulatory_body_name': 'PNG Nursing Council',
                    'country': 'Papua New Guinea', 'registration_status': school['status'],
                    'source_reference': SOURCE_REFERENCE, 'source_metadata': metadata, 'is_active': True}
                if not school['recognised']:
                    changes['ownership'] = 'private'
                self._write(target, changes)
        for source in original:
            school = match_nursing_school(source.name)
            if not school or not self._is_nursing_master(source) or source.name == school['name']:
                continue
            target = targets[school['name']]
            self.changes.append(['workforce.TrainingInstitution', source.name, school['name'], 1])
            if not self.apply:
                self.summary['master_aliases_retained'] += 1
                continue
            metadata = dict(source.source_metadata or {})
            metadata['nursing_canonical_institution_id'] = target.pk
            metadata['higher_education_reference'] = {**self.provenance, 'recognised': school['recognised'], 'status': school['status']}
            # A shared master used by another office remains available to it.
            has_other_qualifications = Qualification.objects.filter(institution=source).exclude(content_type__model__in=NURSING_TARGETS).exists()
            self._write(source, {'source_metadata': metadata, 'is_active': bool(has_other_qualifications)})
            for student in HealthStudent.objects.filter(institution=source):
                self._write(student, {'institution_id': target.pk})
            for qualification in Qualification.objects.filter(institution=source, content_type__model__in=NURSING_TARGETS):
                self._write(qualification, {'institution_id': target.pk})
        return targets

    def _labels(self, queryset, field):
        payload_field = 'raw_payload' if any(f.name == 'raw_payload' for f in queryset.model._meta.fields) else None
        labels = list(queryset.values(field).annotate(n=Count('pk')).order_by(field))
        for row in labels:
            old = row[field]
            school = match_nursing_school(old)
            if not school or old == school['name']:
                continue
            self.changes.append([queryset.model._meta.label, old, school['name'], row['n']])
            if not self.apply:
                self.summary[queryset.model._meta.label] += row['n']
                continue
            fields = ['pk', field] + ([payload_field] if payload_field else [])
            for obj in queryset.filter(**{field: old}).only(*fields).iterator(chunk_size=500):
                changes = {field: school['name']}
                if payload_field:
                    original = getattr(obj, payload_field)
                    payload = dict(original) if isinstance(original, dict) else {'_original_payload': original}
                    history = dict(payload.get('_nursing_school_reconciliation') or {})
                    history[field] = {'original_label': old, 'canonical_label': school['name'], **self.provenance}
                    payload['_nursing_school_reconciliation'] = history
                    changes[payload_field] = payload
                self._write(obj, changes)

    def _snapshot_aliases(self, targets):
        for alias in NursingInstitutionAlias.objects.all().iterator():
            school = match_nursing_school(alias.raw_name)
            if not school or not targets[school['name']]:
                continue
            target = targets[school['name']]
            self._write(alias, {'verified_institution_id': target.pk, 'normalized_name': normalize_name_key(school['name']), 'status': 'verified', 'confidence': 100})

    def _maps(self, targets):
        queryset = MappedEntity.objects.filter(office_scope__in=['nursing', 'shared'], entity_type__in=['school', 'institution'])
        for obj in queryset.order_by('pk'):
            if obj.source_model.lower() in {'traininginstitution', 'workforce.traininginstitution'} and obj.source_object_id.isdigit():
                source_master = TrainingInstitution.objects.filter(pk=int(obj.source_object_id)).first()
                if source_master and not self._is_nursing_master(source_master):
                    continue
            school = match_nursing_school(obj.name)
            if not school:
                continue
            canonical_key = school['name'].lower()
            collision = MappedEntity.objects.filter(normalized_name__iexact=canonical_key, entity_type=obj.entity_type, office_scope=obj.office_scope, province=obj.province).exclude(pk=obj.pk).first()
            changes = {'name': school['name']}
            if collision:
                changes['is_active'] = False
            else:
                changes['normalized_name'] = canonical_key
                if obj.source_model.lower() in {'traininginstitution', 'workforce.traininginstitution'} and targets[school['name']]:
                    changes['source_object_id'] = str(targets[school['name']].pk)
            old_name = obj.name
            self._write(obj, changes)
            if self.apply and old_name != school['name']:
                alias, created = MappedEntityAlias.objects.get_or_create(entity=collision or obj, raw_name=old_name,
                    defaults={'normalized_name': old_name.lower(), 'status': 'verified', 'source': SOURCE_REFERENCE})
                if created:
                    self.backup.write(json.dumps({'model': alias._meta.label, 'created_pk': alias.pk}) + '\n')

    def _unmatched(self):
        rows = []
        datasets = [(PracticingLicenseRecord.objects.filter(target_model__in=NURSING_TARGETS).exclude(batch__source_kind='medical_board_workbook'), 'institution_name'),
                    (NursingLifecycleFact.objects.filter(snapshot__is_active=True), 'institution')]
        for queryset, field in datasets:
            for row in queryset.exclude(**{field: ''}).values(field).annotate(n=Count('pk')).order_by(field):
                label = row[field]
                if not match_nursing_school(label) and not is_overseas_institution(label):
                    rows.append([queryset.model._meta.label, label, row['n'], 'No unambiguous identity in supplied list; retained for review'])
        with (self.output / 'unmatched_for_review.csv').open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['Model', 'Source label', 'Records', 'Review reason'])
            writer.writerows(rows)
