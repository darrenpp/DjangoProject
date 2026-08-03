import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.ocr.models import OCRCorrection


class Command(BaseCommand):
    help = (
        "Export registrar-approved, reviewed-and-corrected OCR examples as a "
        "versioned JSONL dataset. Unverified uploads are always excluded."
    )

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True)
        parser.add_argument("--dataset-version", default="ocr-training-2026.1")

    def handle(self, *args, **options):
        output_path = Path(options["output"]).expanduser().resolve()
        dataset_version = options["dataset_version"]
        examples = (
            OCRCorrection.objects.select_related("ocr_document", "corrected_by", "approved_by")
            .filter(
                approved_for_training=True,
                approved_at__isnull=False,
                dataset_version=dataset_version,
                ocr_document__review_status="corrected",
            )
            .order_by("created_at", "pk")
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        try:
            with output_path.open("w", encoding="utf-8") as dataset:
                for example in examples.iterator():
                    payload = {
                        "dataset_version": example.dataset_version,
                        "document_id": example.ocr_document_id,
                        "pipeline_version": example.ocr_document.ai_pipeline_version,
                        "form_type": example.ocr_document.form_type,
                        "regulatory_body": example.ocr_document.regulatory_body,
                        "ocr_text": example.ocr_document.extracted_text,
                        "ocr_fields": example.before_values,
                        "corrected_fields": example.corrected_values,
                        "changed_fields": example.changed_fields,
                        "field_confidences": example.ocr_document.field_confidences,
                        "approved_at": example.approved_at.isoformat(),
                    }
                    dataset.write(json.dumps(payload, ensure_ascii=False) + "\n")
                    count += 1
        except OSError as exc:
            raise CommandError(f"Could not write training dataset: {exc}") from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Exported {count} approved example(s) to {output_path}"
            )
        )
