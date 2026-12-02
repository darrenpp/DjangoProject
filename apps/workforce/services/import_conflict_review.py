"""Queue identifier conflicts for human review without changing import rows."""

from hashlib import sha256

from django.contrib.contenttypes.models import ContentType
from django.db.models import Count

from apps.common.models import DuplicateReviewQueue
from apps.workforce.models import PracticingLicenseRecord


def queue_identifier_conflict_reviews(*, batches):
    batch_ids = sorted({batch.pk for batch in batches if getattr(batch, "pk", None)})
    if not batch_ids:
        return {"groups_detected": 0, "reviews_created": 0, "reviews_existing": 0}
    records = PracticingLicenseRecord.objects.filter(batch_id__in=batch_ids)
    content_type = ContentType.objects.get_for_model(PracticingLicenseRecord)
    detected = created = existing = 0
    for identifier_field in ("registration_no", "practitioner_number"):
        groups = (records.exclude(**{identifier_field: ""}).values("target_model", identifier_field)
                  .annotate(member_count=Count("id"), distinct_name_count=Count("full_name", distinct=True))
                  .filter(member_count__gt=1, distinct_name_count__gt=1))
        for group in groups:
            member_ids = list(records.filter(target_model=group["target_model"], **{identifier_field: group[identifier_field]}).order_by("id").values_list("id", flat=True))
            if len(member_ids) < 2:
                continue
            detected += 1
            review_key = sha256(f"identifier-conflict:{identifier_field}:{group['target_model']}:{','.join(map(str, member_ids))}".encode()).hexdigest()
            if DuplicateReviewQueue.objects.filter(content_type=content_type, suspected_duplicate__review_key=review_key).exists():
                existing += 1
                continue
            DuplicateReviewQueue.objects.create(content_type=content_type, object_id=member_ids[0], similarity_score=0.99, status="pending", suspected_duplicate={
                "audit_type": "conflicting_import_identifier", "review_key": review_key, "target_model": group["target_model"], "identifier_field": identifier_field, "member_ids": member_ids, "member_count": len(member_ids), "distinct_name_count": group["distinct_name_count"], "source_batch_ids": batch_ids, "resolution": "authorised_reviewer_required_no_automatic_merge",
            })
            created += 1
    return {"groups_detected": detected, "reviews_created": created, "reviews_existing": existing}
