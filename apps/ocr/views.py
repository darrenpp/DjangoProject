from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views import View

from apps.documents.access import can_access_document_repository, can_view_document, visible_document_scopes_for_user

from .forms import OCRImportForm, OCRStructuredReviewForm
from .models import OCRDocument


REFERENCE_LABELS = {
    "official_receipt_numbers": "Official Receipt Numbers",
    "atp_numbers": "ATP Numbers",
    "registration_numbers": "Registration Numbers",
    "practitioner_numbers": "Practitioner Numbers",
    "license_numbers": "Licence Numbers",
    "years": "Years",
}


class OCRImportView(LoginRequiredMixin, View):
    def _visible_scopes(self, user):
        return visible_document_scopes_for_user(user) if can_access_document_repository(user) else []

    def _visible_documents(self, user):
        visible_scopes = self._visible_scopes(user)
        if not visible_scopes:
            return OCRDocument.objects.none()
        return (
            OCRDocument.objects
            .select_related("document_version__document")
            .filter(
                Q(document_version__isnull=True)
                | Q(document_version__document__office_scope__in=visible_scopes)
            )
        )

    def _filtered_documents(self, request):
        queryset = self._visible_documents(request.user)
        query = request.GET.get("q", "").strip()
        form_type = request.GET.get("form_type", "").strip()
        regulatory_body = request.GET.get("regulatory_body", "").strip()
        processing_status = request.GET.get("processing_status", "").strip()
        review_status = request.GET.get("review_status", "").strip()
        import_ready = request.GET.get("import_ready", "").strip()
        if query:
            queryset = queryset.filter(
                Q(applicant_name__icontains=query)
                | Q(registration_number__icontains=query)
                | Q(practitioner_number__icontains=query)
                | Q(extracted_text__icontains=query)
                | Q(file__icontains=query)
            )
        if form_type:
            queryset = queryset.filter(form_type=form_type)
        if regulatory_body:
            queryset = queryset.filter(regulatory_body=regulatory_body)
        if processing_status:
            queryset = queryset.filter(processing_status=processing_status)
        if review_status:
            queryset = queryset.filter(review_status=review_status)
        if import_ready in {"yes", "no"}:
            queryset = queryset.filter(import_ready=(import_ready == "yes"))

        sort_map = {
            "newest": "-processed_at",
            "oldest": "processed_at",
            "applicant": "applicant_name",
            "form_type": "form_type",
            "confidence": "-average_confidence",
            "registration": "registration_number",
        }
        sort = request.GET.get("sort", "newest")
        return queryset.order_by(sort_map.get(sort, "-processed_at")), {
            "q": query,
            "form_type": form_type,
            "regulatory_body": regulatory_body,
            "processing_status": processing_status,
            "review_status": review_status,
            "import_ready": import_ready,
            "sort": sort,
        }

    def _context(self, request, form=None):
        queryset, filters = self._filtered_documents(request)
        page = Paginator(queryset, 25).get_page(request.GET.get("page"))
        return {
            "form": form or OCRImportForm(visible_scopes=self._visible_scopes(request.user)),
            "ocr_documents": page,
            "filters": filters,
            "form_type_choices": OCRStructuredReviewForm.base_fields["form_type"].choices,
            "regulatory_body_choices": OCRDocument.REGULATORY_BODY_CHOICES,
            "processing_status_choices": OCRDocument.STATUS_CHOICES,
            "review_status_choices": OCRDocument.REVIEW_STATUS_CHOICES,
            "import_ready_choices": (("yes", "Ready"), ("no", "Not ready")),
        }

    def get(self, request):
        if not can_access_document_repository(request.user):
            return render(request, 'ocr/import_pdf.html', {"forbidden": True}, status=403)
        return render(request, 'ocr/import_pdf.html', self._context(request))

    def post(self, request):
        if not can_access_document_repository(request.user):
            return render(request, 'ocr/import_pdf.html', {"forbidden": True}, status=403)

        form = OCRImportForm(request.POST, request.FILES, visible_scopes=self._visible_scopes(request.user))
        if form.is_valid():
            doc = OCRDocument.objects.create(
                file=form.cleaned_data["pdf_file"],
                document_version=form.cleaned_data.get("document_version"),
            )
            processed = doc.process_ocr(raise_errors=False)

            if processed:
                messages.success(request, "OCR processed successfully. Extracted text saved.")
            else:
                messages.error(
                    request,
                    "The file was uploaded, but OCR processing failed: "
                    f"{doc.processing_error}",
                )
            return redirect('ocr_detail', pk=doc.pk)

        messages.error(request, "Please upload a file and correct any OCR form errors.")
        return render(
            request,
            'ocr/import_pdf.html',
            {
                "form": form,
                **self._context(request, form),
            },
            status=400,
        )


class OCRDetailView(LoginRequiredMixin, View):
    @staticmethod
    def _can_approve_training(user):
        return getattr(user, "role", "") in {"admin", "registrar"} or user.is_superuser

    def _review_form(self, request, ocr_document, data=None):
        kwargs = {
            "ocr_document": ocr_document,
            "reviewer": request.user,
            "allow_training_approval": self._can_approve_training(request.user),
        }
        if data is not None:
            return OCRStructuredReviewForm(data, **kwargs)
        return OCRStructuredReviewForm(**kwargs)

    @staticmethod
    def _field_rows(ocr_document):
        return [
            {
                "name": name,
                "label": name.replace("_", " ").title(),
                "value": value,
                "confidence": round(float((ocr_document.field_confidences or {}).get(name, 0)) * 100),
            }
            for name, value in (ocr_document.extracted_fields or {}).items()
        ]

    def get(self, request, pk):
        if not can_access_document_repository(request.user):
            return render(request, 'ocr/detail.html', {"forbidden": True}, status=403)

        ocr_document = get_object_or_404(
            OCRDocument.objects.select_related("document_version__document"),
            pk=pk,
        )
        if ocr_document.document_version and not can_view_document(request.user, ocr_document.document_version.document):
            return render(request, 'ocr/detail.html', {"forbidden": True}, status=403)

        metadata_rows = [
            {
                "label": REFERENCE_LABELS.get(key, key.replace("_", " ").title()),
                "values": values,
            }
            for key, values in (ocr_document.extracted_metadata or {}).items()
        ]
        return render(request, 'ocr/detail.html', {
            "ocr_document": ocr_document,
            "metadata_rows": metadata_rows,
            "review_form": self._review_form(request, ocr_document),
            "field_rows": self._field_rows(ocr_document),
            "correction_history": ocr_document.corrections.select_related("corrected_by", "approved_by")[:20],
        })

    def post(self, request, pk):
        if not can_access_document_repository(request.user):
            return render(request, 'ocr/detail.html', {"forbidden": True}, status=403)
        ocr_document = get_object_or_404(
            OCRDocument.objects.select_related("document_version__document"),
            pk=pk,
        )
        if ocr_document.document_version and not can_view_document(request.user, ocr_document.document_version.document):
            return render(request, 'ocr/detail.html', {"forbidden": True}, status=403)
        form = self._review_form(request, ocr_document, request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Structured OCR fields and review status were saved.")
            return redirect("ocr_detail", pk=ocr_document.pk)
        metadata_rows = [
            {
                "label": REFERENCE_LABELS.get(key, key.replace("_", " ").title()),
                "values": values,
            }
            for key, values in (ocr_document.extracted_metadata or {}).items()
        ]
        return render(request, "ocr/detail.html", {
            "ocr_document": ocr_document,
            "metadata_rows": metadata_rows,
            "review_form": form,
            "field_rows": self._field_rows(ocr_document),
            "correction_history": ocr_document.corrections.select_related("corrected_by", "approved_by")[:20],
        }, status=400)
