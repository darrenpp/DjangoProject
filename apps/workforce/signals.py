from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.dashboard.report_freshness import mark_import_batch_reports_stale
from apps.workforce.models import CommunityHealthWorker, DataImportBatch, MedicalDoctor, PracticingLicenseRecord


@receiver(post_save, sender=MedicalDoctor)
@receiver(post_save, sender=CommunityHealthWorker)
@receiver(post_save, sender=PracticingLicenseRecord)
def refresh_existing_medical_review(sender, instance, created=False, raw=False, using='default', **kwargs):
    # Refresh saved tasks through Records Hub, approved profile corrections,
    # licence/payment sync, admin and application workflows. Importers create
    # their tasks explicitly; avoid turning every raw import into a new task.
    if raw or created:
        return
    from apps.workforce.services.medical_review_sync import sync_medical_record_review
    sync_medical_record_review(instance, using=using)


@receiver(post_save, sender=DataImportBatch)
def mark_reports_stale_after_completed_import(sender, instance, **kwargs):
    if instance.status != 'completed':
        return

    completed_key = instance.completed_at.isoformat() if instance.completed_at else 'completed'
    cache_key = f'report-freshness:import-batch-marked:{instance.pk}:{completed_key}'
    if cache.get(cache_key):
        return

    def mark_once():
        mark_import_batch_reports_stale(instance)
        cache.set(cache_key, True, 60 * 60 * 24 * 30)

    transaction.on_commit(mark_once)


from apps.workforce.models import Application

@receiver(post_save,sender=Application)
def initialise_medical_case(sender,instance,raw=False,**kwargs):
    if raw or instance.status!='pending':return
    from apps.workforce.services.medical_case_workflow import ensure_case
    ensure_case(instance)
