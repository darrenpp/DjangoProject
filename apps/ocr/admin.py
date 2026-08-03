from django.contrib import admin

from .models import OCRCorrection, OCRDocument


@admin.register(OCRDocument)
class OCRDocumentAdmin(admin.ModelAdmin):
    list_display = (
        "id", "form_type", "regulatory_body", "applicant_name",
        "registration_number", "review_status", "processing_status", "processed_at",
        "import_ready",
    )
    list_filter = ("form_type", "regulatory_body", "review_status", "import_ready", "processing_status", "processed_at")
    search_fields = (
        "applicant_name", "registration_number", "practitioner_number",
        "extracted_text", "file",
    )
    date_hierarchy = "processed_at"
    readonly_fields = (
        "processed_at", "processing_error", "extracted_metadata",
        "extracted_fields", "average_confidence",
        "field_confidences", "preprocessing_metadata", "ai_pipeline_version", "import_ready",
    )


@admin.register(OCRCorrection)
class OCRCorrectionAdmin(admin.ModelAdmin):
    list_display = (
        "id", "ocr_document", "corrected_by", "dataset_version",
        "approved_for_training", "approved_by", "created_at",
    )
    list_filter = ("approved_for_training", "dataset_version", "created_at")
    search_fields = ("ocr_document__file", "corrected_by__username", "changed_fields")
    readonly_fields = (
        "ocr_document", "corrected_by", "before_values", "corrected_values",
        "changed_fields", "dataset_version", "created_at",
    )
