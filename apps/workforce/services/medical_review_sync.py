"""Keep Medical Board data-quality tasks aligned with saved record contents."""
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone

from apps.workforce.models import AuditLog, CommunityHealthWorker, MedicalDoctor, MissingDataReview, PracticingLicenseRecord
from .data_quality import (
    PROFILE_REQUIRED_FIELDS, _imported_record_quality_issues, _professional_quality_issues,
    _professional_type, _record_email, _record_name, _record_registration, _severity,
)


MEDICAL_MODELS = {'medicaldoctor', 'communityhealthworker', 'other'}


def medical_record_issues(record):
    if isinstance(record, (MedicalDoctor, CommunityHealthWorker)):
        return _professional_quality_issues(record, PROFILE_REQUIRED_FIELDS[type(record)])
    if isinstance(record, PracticingLicenseRecord) and record.target_model in MEDICAL_MODELS:
        if record.target_model == 'other' and record.batch.source_kind != 'medical_board_workbook':
            return None
        return _imported_record_quality_issues(record)
    return None


def sync_medical_record_review(record, *, create=False, actor=None, using='default'):
    """Refresh an existing task; explicit staff entry may create a new task.

    A record save is not a registration/licence approval. A manually resolved
    task stays resolved unless new problems have appeared since that decision.
    """
    issues = medical_record_issues(record)
    if issues is None or not record.pk:
        return None
    content_type = ContentType.objects.db_manager(using).get_for_model(record)
    with transaction.atomic(using=using):
        # Re-read under a row lock: a concurrent staff edit or a reconciliation
        # batch must not overwrite the task with an older in-memory snapshot.
        record = type(record).objects.using(using).select_for_update().get(pk=record.pk)
        issues = medical_record_issues(record)
        if issues is None:
            return None
        review = MissingDataReview.objects.using(using).select_for_update().filter(
            content_type=content_type, object_id=record.pk,
        ).first()
        if review is None and (not create or not issues):
            return None
        old = {'status': review.status, 'missing_fields': review.missing_fields,
               'missing_count': review.missing_count} if review else {}
        if review is None:
            review = MissingDataReview(content_type=content_type, object_id=record.pk)
        elif review.status == 'resolved' and issues and set(issues).issubset(set(review.missing_fields)):
            return review
        values = {
            'full_name': _record_name(record)[:255],
            'registration_no': _record_registration(record)[:100],
            'email': _record_email(record),
            'professional_type': _professional_type(record)[:80],
            'missing_fields': issues, 'missing_count': len(issues),
            'severity': _severity(issues) if issues else review.severity,
            'status': ('notified' if review.status == 'notified' else 'under_review') if issues else 'resolved',
            'resolved_at': None if issues else (review.resolved_at or timezone.now()),
        }
        if isinstance(record, PracticingLicenseRecord) and not review.pk:
            values.update(source_label=record.source_sheet_name[:255], source_row=record.source_row)
        if review.pk and all(getattr(review, key) == value for key, value in values.items()):
            return review
        for key, value in values.items():
            setattr(review, key, value)
        review.save(using=using)
        AuditLog.objects.using(using).create(
            actor=actor, action='MEDICAL_DATA_REVIEW_RECONCILED', entity_type='MissingDataReview',
            entity_id=str(review.pk), old_values_json=old,
            new_values_json={'status': review.status, 'missing_fields': issues, 'missing_count': len(issues),
                             'record_model': record._meta.model_name, 'record_id': record.pk},
        )
        return review


def medical_record_review_context(record):
    issues = medical_record_issues(record)
    if issues is None:
        return None
    review = MissingDataReview.objects.filter(
        content_type=ContentType.objects.get_for_model(record), object_id=record.pk,
    ).first()
    return {'issues': issues, 'review': review, 'complete': not issues}
