from django.test import TestCase

from apps.common.models import DuplicateReviewQueue
from apps.workforce.models import DataImportBatch, PracticingLicenseRecord
from apps.workforce.services.import_conflict_review import queue_identifier_conflict_reviews


class ImportConflictReviewTests(TestCase):
    def test_conflicting_identifier_is_queued_without_sensitive_values(self):
        batch = DataImportBatch.objects.create(source_file_name="conflict.xlsx", source_kind="medical_board_workbook", status="completed")
        shared = {"batch": batch, "record_type": "full", "target_model": "other", "registration_no": "HEO-CONFLICT-1", "category": "Health Extension Officer"}
        first = PracticingLicenseRecord.objects.create(**shared, source_sheet_name="HEO one", source_row=2, full_name="First Test Officer")
        PracticingLicenseRecord.objects.create(**shared, source_sheet_name="HEO two", source_row=2, full_name="Second Test Officer")

        first_result = queue_identifier_conflict_reviews(batches=[batch])
        second_result = queue_identifier_conflict_reviews(batches=[batch])
        review = DuplicateReviewQueue.objects.get()

        self.assertEqual(first_result, {"groups_detected": 1, "reviews_created": 1, "reviews_existing": 0})
        self.assertEqual(second_result, {"groups_detected": 1, "reviews_created": 0, "reviews_existing": 1})
        self.assertEqual(review.object_id, first.pk)
        self.assertNotIn("First Test Officer", str(review.suspected_duplicate))
        self.assertNotIn("HEO-CONFLICT-1", str(review.suspected_duplicate))
