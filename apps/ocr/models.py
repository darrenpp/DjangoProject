from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from django.db import models
from django.conf import settings

from apps.documents.models import DocumentAuditEvent, DocumentVersion
from apps.documents.services import extract_reference_candidates
from .extraction import analyse_ocr_text
from .ai_pipeline import (
    OCR_PIPELINE_VERSION,
    build_field_confidences,
    evaluate_import_readiness,
    preprocess_form_image,
)
from .scoping import (
    coerce_classification_for_scope,
    trusted_ocr_scope_from_document_version,
)

easyocr = SimpleNamespace(Reader=None)


class OCREngineUnavailable(RuntimeError):
    pass


def _easyocr_module():
    global easyocr
    if getattr(easyocr, "Reader", None) is not None:
        return easyocr
    try:
        import easyocr as easyocr_module
    except ImportError:
        return easyocr
    easyocr = easyocr_module
    return easyocr


@contextmanager
def _silence_ocr_console_output():
    """Prevent OCR library progress output from breaking Windows charmap streams."""
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        yield


class OCRDocument(models.Model):
    OFFICE_SCOPE_CHOICES = [
        ("general", "General Registry"),
        ("nursing", "Nursing Council"),
        ("medical", "Medical Board"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    ]
    REVIEW_STATUS_CHOICES = [
        ("new", "Needs Review"),
        ("reviewed", "Reviewed"),
        ("corrected", "Reviewed and Corrected"),
        ("imported", "Imported"),
        ("rejected", "Rejected"),
    ]
    REGULATORY_BODY_CHOICES = [
        ("unknown", "Unclassified"),
        ("nursing", "Nursing Council"),
        ("medical", "Medical Board"),
    ]
    MATCH_STATUS_CHOICES = [
        ("unmatched", "No safe account match"),
        ("suggested", "Existing account suggested"),
        ("staged", "Profile update staged for review"),
        ("rejected", "Match rejected"),
    ]

    file = models.FileField(upload_to='ocr/')
    extracted_text = models.TextField(blank=True)
    extracted_metadata = models.JSONField(default=dict, blank=True)
    extracted_fields = models.JSONField(default=dict, blank=True)
    field_confidences = models.JSONField(default=dict, blank=True)
    preprocessing_metadata = models.JSONField(default=dict, blank=True)
    ai_pipeline_version = models.CharField(max_length=60, default=OCR_PIPELINE_VERSION)
    import_ready = models.BooleanField(default=False, db_index=True)
    form_type = models.CharField(max_length=40, default="UNKNOWN", db_index=True)
    regulatory_body = models.CharField(
        max_length=20,
        choices=REGULATORY_BODY_CHOICES,
        default="unknown",
        db_index=True,
    )
    review_status = models.CharField(
        max_length=20,
        choices=REVIEW_STATUS_CHOICES,
        default="new",
        db_index=True,
    )
    applicant_name = models.CharField(max_length=255, blank=True, db_index=True)
    registration_number = models.CharField(max_length=100, blank=True, db_index=True)
    practitioner_number = models.CharField(max_length=100, blank=True, db_index=True)
    average_confidence = models.FloatField(default=0)
    document_version = models.ForeignKey(
        DocumentVersion,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ocr_documents",
    )
    # A standalone scan carries its own body scope; linked repository records
    # continue to inherit the trusted document scope.
    office_scope = models.CharField(
        max_length=20,
        choices=OFFICE_SCOPE_CHOICES,
        default="",
        blank=True,
        db_index=True,
    )
    processing_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    processing_error = models.TextField(blank=True)
    proposed_profile_changes = models.JSONField(default=dict, blank=True)
    matched_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="matched_ocr_documents",
    )
    profile_update_request = models.ForeignKey(
        "workforce.ProfessionalProfileUpdateRequest",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_ocr_documents",
    )
    match_status = models.CharField(
        max_length=20,
        choices=MATCH_STATUS_CHOICES,
        default="unmatched",
        db_index=True,
    )
    match_method = models.CharField(max_length=120, blank=True)
    matched_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(auto_now_add=True)

    @property
    def confidence_percent(self):
        return round((self.average_confidence or 0) * 100)

    @property
    def effective_office_scope(self):
        """Return the document-controlled scope without trusting OCR labels."""
        linked_scope = trusted_ocr_scope_from_document_version(self.document_version)
        if linked_scope:
            return linked_scope
        if self.office_scope in {"general", "nursing", "medical"}:
            return self.office_scope
        if self.regulatory_body in {"nursing", "medical"}:
            return self.regulatory_body
        return ""

    def process_ocr(self, *, raise_errors=True, trusted_regulatory_body=""):
        try:
            self._last_confidence = 0
            self._last_rotation = 0
            self._last_ocr_result = []
            self._last_preprocessing = {}
            self.extracted_text = self._extract_text()
            self.extracted_metadata = extract_reference_candidates(self.extracted_text)
            if getattr(self, "_last_rotation", 0):
                self.extracted_metadata["ocr_rotation_degrees"] = [self._last_rotation]
            analysis = analyse_ocr_text(self.extracted_text)
            trusted_scope = trusted_regulatory_body or trusted_ocr_scope_from_document_version(self.document_version)
            detected_form_type = analysis["form_type"]
            detected_regulatory_body = analysis["regulatory_body"]
            form_type, regulatory_body = coerce_classification_for_scope(
                detected_form_type,
                detected_regulatory_body,
                trusted_scope,
            )
            if trusted_scope:
                self.extracted_metadata["ocr_detected_classification"] = {
                    "form_type": detected_form_type,
                    "regulatory_body": detected_regulatory_body,
                    "trusted_scope": trusted_scope,
                    "saved_form_type": form_type,
                    "saved_regulatory_body": regulatory_body,
                }
            self.extracted_fields = analysis["fields"]
            self.form_type = form_type
            self.regulatory_body = regulatory_body
            self.applicant_name = self.extracted_fields.get("applicant_name", "")
            self.registration_number = self.extracted_fields.get("registration_number", "")
            self.practitioner_number = self.extracted_fields.get("practitioner_number", "")
            self.average_confidence = round(float(getattr(self, "_last_confidence", 0) or 0), 4)
            self.field_confidences = build_field_confidences(
                self.extracted_fields,
                getattr(self, "_last_ocr_result", []),
                self.average_confidence,
            )
            self.preprocessing_metadata = {
                **getattr(self, "_last_preprocessing", {}),
                "orientation_degrees": getattr(self, "_last_rotation", 0),
            }
            self.ai_pipeline_version = OCR_PIPELINE_VERSION
            readiness = evaluate_import_readiness(
                self.form_type,
                self.extracted_fields,
                self.field_confidences,
                self.review_status,
            )
            self.import_ready = readiness["ready"]
            self.extracted_metadata["import_readiness"] = readiness
            self.processing_status = "completed"
            self.processing_error = ""
            self.save()

            # A suggestion is non-authoritative.  It may only identify a
            # strong existing-account candidate for a later staff review.
            try:
                from .profile_linking import refresh_existing_account_suggestion
                refresh_existing_account_suggestion(self)
            except Exception:
                # OCR output remains available even if optional matching is
                # unavailable (for example while the related migration waits
                # to be applied during a staged deployment).
                pass

            if self.document_version:
                self.document_version.extracted_text = self.extracted_text
                self.document_version.save()
                document = self.document_version.document
                merged_metadata = dict(document.metadata or {})
                if self.extracted_metadata:
                    merged_metadata["extracted_references"] = self.extracted_metadata
                    document.metadata = merged_metadata
                    document.save(update_fields=["metadata", "updated_at"])
                DocumentAuditEvent.objects.create(
                    document=document,
                    version=self.document_version,
                    event_type="ocr_processed",
                    details={
                        "ocr_document_id": self.pk,
                        "references": self.extracted_metadata,
                        "form_type": self.form_type,
                        "structured_fields": self.extracted_fields,
                    },
                )
        except Exception as exc:
            self.processing_status = "failed"
            self.processing_error = str(exc)
            self.save(update_fields=["processing_status", "processing_error"])
            if raise_errors:
                raise
            return False
        return True

    def _extract_text(self):
        extension = Path(self.file.name or "").suffix.lower()
        if extension == ".pdf":
            text = self._extract_pdf_text_layer()
            if text.strip():
                return text
            return self._extract_scanned_pdf_with_easyocr()
        return self._extract_image_with_easyocr(self.file.path)

    def _reader(self):
        easyocr_module = _easyocr_module()
        if easyocr_module.Reader is None:
            raise OCREngineUnavailable(
                "EasyOCR is not installed for this Python runtime. "
                "Install easyocr in the active virtual environment, then retry OCR processing."
            )
        try:
            with _silence_ocr_console_output():
                return easyocr_module.Reader(['en'], gpu=False, verbose=False)
        except TypeError:
            with _silence_ocr_console_output():
                return easyocr_module.Reader(['en'], gpu=False)

    def _extract_image_with_easyocr(self, image_path):
        text, confidences, rotation = self._ocr_image_best_orientation(
            self._reader(),
            image_path,
        )
        self._last_confidence = sum(confidences) / len(confidences) if confidences else 0
        self._last_rotation = rotation
        return text

    def _readtext(self, reader, image_path):
        with _silence_ocr_console_output():
            return reader.readtext(str(image_path))

    @staticmethod
    def _ocr_result_values(result):
        text = " ".join(
            str(item[1]).strip()
            for item in result
            if len(item) > 1 and str(item[1]).strip()
        )
        confidences = [
            float(item[2])
            for item in result
            if len(item) > 2 and isinstance(item[2], (int, float))
        ]
        return text, confidences

    @staticmethod
    def _ocr_candidate_score(text, confidences):
        analysis = analyse_ocr_text(text)
        classification_bonus = 3 if analysis["form_type"] != "UNKNOWN" else 0
        average_confidence = sum(confidences) / len(confidences) if confidences else 0
        readable_words = sum(
            1 for token in text.split()
            if len(token) >= 3 and sum(character.isalpha() for character in token) >= len(token) * 0.7
        )
        return classification_bonus + average_confidence + min(readable_words, 100) / 100

    def _ocr_image_best_orientation(self, reader, image_path):
        """OCR a scan upright, retrying rotated pages when classification fails."""
        from PIL import Image, ImageOps

        with Image.open(image_path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            candidates = [(0, image.copy())]
            # Phone captures of portrait forms are commonly stored as landscape.
            # Try the likely upright direction first, then the remaining directions.
            candidates.extend(
                (degrees, image.rotate(degrees, expand=True))
                for degrees in (90, 270, 180)
            )

        best = ("", [], 0, -1, [], {})
        with TemporaryDirectory() as temp_dir:
            for degrees, candidate in candidates:
                prepared, preprocessing = preprocess_form_image(candidate)
                candidate_path = Path(temp_dir) / f"ocr-{degrees}.png"
                prepared.save(candidate_path)
                result = self._readtext(reader, candidate_path)
                text, confidences = self._ocr_result_values(result)
                score = self._ocr_candidate_score(text, confidences)
                if score > best[3]:
                    best = (text, confidences, degrees, score, result, preprocessing)
                if analyse_ocr_text(text)["form_type"] != "UNKNOWN":
                    break
        self._last_ocr_result = best[4]
        self._last_preprocessing = best[5]
        return best[0], best[1], best[2]

    def _extract_pdf_text_layer(self):
        try:
            import fitz
        except ImportError:
            return ""

        text_parts = []
        try:
            with fitz.open(self.file.path) as pdf_document:
                for page in pdf_document:
                    text_parts.append(page.get_text("text"))
        except Exception:
            return ""
        text = "\n".join(text_parts).strip()
        if text:
            self._last_confidence = 1
        return text

    def _extract_scanned_pdf_with_easyocr(self):
        try:
            import fitz
        except ImportError as exc:
            raise OCREngineUnavailable(
                "Scanned PDF OCR needs PyMuPDF plus EasyOCR. PyMuPDF is not installed."
            ) from exc

        reader = self._reader()
        text_parts = []
        confidences = []
        with TemporaryDirectory() as temp_dir:
            try:
                with fitz.open(self.file.path) as pdf_document:
                    for page_index, page in enumerate(pdf_document):
                        pixmap = page.get_pixmap(dpi=200)
                        image_path = Path(temp_dir) / f"page-{page_index + 1}.png"
                        pixmap.save(str(image_path))
                        page_text, page_confidences, _rotation = self._ocr_image_best_orientation(
                            reader,
                            image_path,
                        )
                        text_parts.append(page_text)
                        confidences.extend(page_confidences)
            except Exception:
                result = self._readtext(reader, self.file.path)
                text_parts.extend(text[1] for text in result)
                confidences.extend(
                    item[2] for item in result
                    if len(item) > 2 and isinstance(item[2], (int, float))
                )
        self._last_confidence = sum(confidences) / len(confidences) if confidences else 0
        return " ".join(text_parts)


class OCRCorrection(models.Model):
    ocr_document = models.ForeignKey(
        OCRDocument,
        on_delete=models.CASCADE,
        related_name="corrections",
    )
    corrected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="ocr_corrections",
    )
    before_values = models.JSONField(default=dict)
    corrected_values = models.JSONField(default=dict)
    changed_fields = models.JSONField(default=list)
    dataset_version = models.CharField(max_length=40, default="ocr-training-2026.1")
    approved_for_training = models.BooleanField(default=False, db_index=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_ocr_training_examples",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"OCR correction {self.pk} for document {self.ocr_document_id}"
