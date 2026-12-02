"""One scope definition for review cards, queues and dashboard summaries."""
from django.db.models import Q, Subquery

from apps.dashboard.access import MEDICAL_BOARD_FORM_CODES, MEDICAL_BOARD_PROFESSIONAL_MODELS, NURSING_COUNCIL_PROFESSIONAL_MODELS
from apps.dashboard.models import Receipt
from apps.workforce.models import MissingDataReview, PracticingLicenseRecord

IMPORT_TARGETS = {
    'medical': {'medicaldoctor', 'communityhealthworker', 'other'},
    'nursing': {'nursingprofessional', 'midwife', 'nurseaide', 'healthstudent'},
}


def receipt_scope_filter(scope):
    # Application and payer links are stronger evidence than the entering user.
    no_application = Q(application__isnull=True)
    unassigned = no_application & Q(payer_content_type__isnull=True)
    if scope == 'medical':
        return (Q(application__form_code__in=MEDICAL_BOARD_FORM_CODES)
                | (no_application & Q(payer_content_type__model__in=MEDICAL_BOARD_PROFESSIONAL_MODELS))
                | (unassigned & (Q(user__role__in={'doctor', 'chw'}) | Q(user__department__icontains='medical')
                                 | Q(user__username__icontains='medical') | Q(user__username__icontains='doctor')
                                 | Q(user__username__icontains='chw'))))
    if scope == 'nursing':
        return ((Q(application__isnull=False) & ~Q(application__form_code__in=MEDICAL_BOARD_FORM_CODES))
                | (no_application & Q(payer_content_type__model__in=NURSING_COUNCIL_PROFESSIONAL_MODELS))
                | (unassigned & (Q(user__isnull=True) | Q(user__role__in={'nurse', 'nurse_aide', 'graduand', 'student'})
                                 | Q(user__department__icontains='nursing') | Q(user__department__icontains='nurse')
                                 | Q(user__username__icontains='nursing') | Q(user__username__icontains='nurse'))))
    return Q()


def receipts_for_scope(scope):
    return Receipt.objects.filter(receipt_scope_filter(scope))


def open_data_quality_reviews(scope=None):
    queryset = MissingDataReview.objects.exclude(status='resolved')
    if scope not in IMPORT_TARGETS:
        return queryset
    models = MEDICAL_BOARD_PROFESSIONAL_MODELS if scope == 'medical' else NURSING_COUNCIL_PROFESSIONAL_MODELS
    if scope == 'medical':
        # Unclassified nursing/import rows also use "other". Only an explicit
        # Medical Board batch establishes that those rows belong to this office.
        imported_ids = PracticingLicenseRecord.objects.filter(
            Q(target_model__in=MEDICAL_BOARD_PROFESSIONAL_MODELS)
            | Q(target_model='other', batch__source_kind='medical_board_workbook')
        ).values('pk')
    else:
        imported_ids = PracticingLicenseRecord.objects.filter(target_model__in=IMPORT_TARGETS[scope]).values('pk')
    receipt_ids = receipts_for_scope(scope).values('pk')
    return queryset.filter(
        Q(content_type__app_label='workforce', content_type__model__in=models)
        | Q(content_type__app_label='workforce', content_type__model='practicinglicenserecord', object_id__in=Subquery(imported_ids))
        | Q(content_type__app_label='dashboard', content_type__model='receipt', object_id__in=Subquery(receipt_ids))
    )
