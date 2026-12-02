from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views import View

from apps.documents.access import (
    can_access_document_repository,
    can_view_document,
    primary_document_scope_for_user,
    visible_document_scopes_for_user,
)

from .forms import OCRImportForm, OCRProfileUpdateProposalForm, OCRStructuredReviewForm
from .models import OCRDocument
from .profile_linking import existing_account_matches_for, stage_profile_update_from_ocr
from .scoping import (
    BODY_SCOPES,
    allowed_form_type_values,
    allowed_regulatory_body_values,
    body_scopes_from_document_scopes,
    coerce_classification_for_scope,
    form_type_choices_for_body_scopes,
    regulatory_body_choices_for_document_scopes,
    trusted_ocr_scope_from_document_version,
)


REFERENCE_LABELS = {
    "official_receipt_numbers": "Official Receipt Numbers",
    "atp_numbers": "ATP Numbers",
    "registration_numbers": "Registration Numbers",
    "practitioner_numbers": "Practitioner Numbers",
    "license_numbers": "Licence Numbers",
    "years": "Years",
}


def _general_linked_ocr_filter(body_scopes):
    body_scopes = set(body_scopes)
    if body_scopes == BODY_SCOPES:
        return Q(regulatory_body__in=["medical", "nursing", "unknown"])
    if body_scopes:
        return Q(regulatory_body__in=[*body_scopes, "unknown"])
    return Q(regulatory_body="unknown")


def _general_linked_ocr_allowed(regulatory_body, body_scopes):
    body_scopes = set(body_scopes)
    if regulatory_body == "unknown":
        return True
    if body_scopes == BODY_SCOPES:
        return regulatory_body in BODY_SCOPES
    return regulatory_body in body_scopes


class OCRImportView(LoginRequiredMixin, View):
    def _visible_scopes(self, user):
        return visible_document_scopes_for_user(user) if can_access_document_repository(user) else []

    def _body_scopes(self, user):
        return body_scopes_from_document_scopes(self._visible_scopes(user))

    def _trusted_upload_scope(self, request, document_version=None):
        linked_scope = trusted_ocr_scope_from_document_version(document_version)
        if linked_scope:
            return linked_scope
        primary_scope = primary_document_scope_for_user(request.user)
        return primary_scope if primary_scope in BODY_SCOPES else ""

    def _visible_documents(self, user):
        visible_scopes = self._visible_scopes(user)
        if not visible_scopes:
            return OCRDocument.objects.none()
        body_scopes = self._body_scopes(user)
        standalone_bodies = set(body_scopes)
        if set(body_scopes) == BODY_SCOPES or not body_scopes:
            standalone_bodies.add("unknown")
        linked_scope_filter = Q(document_version__document__office_scope__in=body_scopes)
        if "general" in visible_scopes:
            linked_scope_filter |= (
                Q(document_version__document__office_scope="general")
                & _general_linked_ocr_filter(body_scopes)
            )
        return (
            OCRDocument.objects
            .select_related("document_version__document")
            .filter(
                Q(document_version__isnull=True, regulatory_body__in=standalone_bodies)
                | (Q(document_version__isnull=False) & linked_scope_filter)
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
            if form_type in allowed_form_type_values(self._body_scopes(request.user)):
                queryset = queryset.filter(form_type=form_type)
            else:
                queryset = queryset.none()
        if regulatory_body:
            if regulatory_body in allowed_regulatory_body_values(self._body_scopes(request.user)):
                queryset = queryset.filter(regulatory_body=regulatory_body)
            else:
                queryset = queryset.none()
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
        body_scopes = self._body_scopes(request.user)
        return {
            "form": form or OCRImportForm(
                visible_scopes=self._visible_scopes(request.user),
                office_scope=primary_document_scope_for_user(request.user),
            ),
            "ocr_documents": page,
            "filters": filters,
            "form_type_choices": form_type_choices_for_body_scopes(body_scopes),
            "regulatory_body_choices": regulatory_body_choices_for_document_scopes(body_scopes),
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

        form = OCRImportForm(
            request.POST,
            request.FILES,
            visible_scopes=self._visible_scopes(request.user),
            office_scope=primary_document_scope_for_user(request.user),
        )
        if form.is_valid():
            trusted_scope = self._trusted_upload_scope(
                request,
                form.cleaned_data.get("document_version"),
            )
            doc = OCRDocument.objects.create(
                file=form.cleaned_data["pdf_file"],
                document_version=form.cleaned_data.get("document_version"),
                regulatory_body=trusted_scope or "unknown",
                office_scope=trusted_scope,
            )
            processed = doc.process_ocr(
                raise_errors=False,
                trusted_regulatory_body=trusted_scope,
            )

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

    @staticmethod
    def _visible_scopes(user):
        return visible_document_scopes_for_user(user) if can_access_document_repository(user) else []

    def _trusted_document_scope(self, request, ocr_document):
        linked_scope = trusted_ocr_scope_from_document_version(ocr_document.document_version)
        if linked_scope:
            return linked_scope
        primary_scope = primary_document_scope_for_user(request.user)
        if primary_scope in BODY_SCOPES and ocr_document.regulatory_body in {primary_scope, "unknown"}:
            return primary_scope
        return ""

    def _can_view_ocr_document(self, request, ocr_document):
        visible_scopes = self._visible_scopes(request.user)
        if not visible_scopes:
            return False
        if ocr_document.document_version:
            document = ocr_document.document_version.document
            if not can_view_document(request.user, document):
                return False
            if document.office_scope == "general":
                body_scopes = body_scopes_from_document_scopes(visible_scopes)
                return _general_linked_ocr_allowed(ocr_document.regulatory_body, body_scopes)
            return True
        body_scopes = body_scopes_from_document_scopes(visible_scopes)
        if ocr_document.regulatory_body in body_scopes:
            return True
        if ocr_document.regulatory_body == "unknown" and (set(body_scopes) == BODY_SCOPES or not body_scopes):
            return True
        return False

    def _enforce_trusted_scope(self, ocr_document, trusted_scope):
        if trusted_scope not in BODY_SCOPES:
            return
        form_type, regulatory_body = coerce_classification_for_scope(
            ocr_document.form_type,
            ocr_document.regulatory_body,
            trusted_scope,
        )
        if form_type == ocr_document.form_type and regulatory_body == ocr_document.regulatory_body:
            return
        metadata = dict(ocr_document.extracted_metadata or {})
        metadata.setdefault("scope_corrections", []).append({
            "previous_form_type": ocr_document.form_type,
            "previous_regulatory_body": ocr_document.regulatory_body,
            "trusted_scope": trusted_scope,
            "saved_form_type": form_type,
            "saved_regulatory_body": regulatory_body,
        })
        ocr_document.form_type = form_type
        ocr_document.regulatory_body = regulatory_body
        ocr_document.extracted_metadata = metadata
        ocr_document.save(update_fields=["form_type", "regulatory_body", "extracted_metadata"])

    def _review_form(self, request, ocr_document, data=None):
        trusted_scope = self._trusted_document_scope(request, ocr_document)
        kwargs = {
            "ocr_document": ocr_document,
            "reviewer": request.user,
            "allow_training_approval": self._can_approve_training(request.user),
            "office_scope": trusted_scope,
            "visible_scopes": self._visible_scopes(request.user),
        }
        if data is not None:
            return OCRStructuredReviewForm(data, **kwargs)
        return OCRStructuredReviewForm(**kwargs)

    def _can_review_profile_update(self, request, ocr_document):
        """Limit OCR-led profile proposals to authorised staff in the visible office."""
        if not self._can_view_ocr_document(request, ocr_document):
            return False
        if not (request.user.is_superuser or getattr(request.user, "role", "") in {"admin", "registrar"}):
            return False
        scope = ocr_document.effective_office_scope
        return scope in BODY_SCOPES

    def _profile_update_context(self, request, ocr_document, proposal_form=None):
        can_review = self._can_review_profile_update(request, ocr_document)
        matches = existing_account_matches_for(ocr_document) if can_review else []
        can_stage = bool(
            can_review
            and matches
            and ocr_document.processing_status == "completed"
            and not ocr_document.profile_update_request_id
        )
        if proposal_form is None and can_stage:
            proposal_form = OCRProfileUpdateProposalForm(
                account_matches=matches,
                initial=ocr_document.proposed_profile_changes or {},
            )
        return {
            "can_review_ocr_profile_update": can_review,
            "ocr_account_matches": matches,
            "can_stage_ocr_profile_update": can_stage,
            "ocr_profile_update_form": proposal_form,
        }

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
            OCRDocument.objects.select_related(
                "document_version__document", "matched_user", "profile_update_request",
            ),
            pk=pk,
        )
        if not self._can_view_ocr_document(request, ocr_document):
            return render(request, 'ocr/detail.html', {"forbidden": True}, status=403)
        self._enforce_trusted_scope(ocr_document, self._trusted_document_scope(request, ocr_document))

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
            **self._profile_update_context(request, ocr_document),
        })

    def post(self, request, pk):
        if not can_access_document_repository(request.user):
            return render(request, 'ocr/detail.html', {"forbidden": True}, status=403)
        ocr_document = get_object_or_404(
            OCRDocument.objects.select_related(
                "document_version__document", "matched_user", "profile_update_request",
            ),
            pk=pk,
        )
        if not self._can_view_ocr_document(request, ocr_document):
            return render(request, 'ocr/detail.html', {"forbidden": True}, status=403)
        self._enforce_trusted_scope(ocr_document, self._trusted_document_scope(request, ocr_document))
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
            **self._profile_update_context(request, ocr_document),
        }, status=400)


class OCRStageProfileUpdateView(LoginRequiredMixin, View):
    """Stage a conservative OCR proposal for registrar approval, never auto-apply it."""

    def post(self, request, pk):
        detail_view = OCRDetailView()
        if not can_access_document_repository(request.user):
            return render(request, "ocr/detail.html", {"forbidden": True}, status=403)

        ocr_document = get_object_or_404(
            OCRDocument.objects.select_related(
                "document_version__document", "matched_user", "profile_update_request",
            ),
            pk=pk,
        )
        if not detail_view._can_view_ocr_document(request, ocr_document):
            return render(request, "ocr/detail.html", {"forbidden": True}, status=403)
        if not detail_view._can_review_profile_update(request, ocr_document):
            return render(request, "ocr/detail.html", {"forbidden": True}, status=403)
        if ocr_document.processing_status != "completed":
            messages.error(request, "Profile updates can only be staged from OCR documents that completed successfully.")
            return redirect("ocr_detail", pk=ocr_document.pk)

        matches = existing_account_matches_for(ocr_document)
        form = OCRProfileUpdateProposalForm(
            request.POST,
            account_matches=matches,
            initial=ocr_document.proposed_profile_changes or {},
        )
        if not form.is_valid():
            context = detail_view._profile_update_context(request, ocr_document, proposal_form=form)
            context.update({
                "ocr_document": ocr_document,
                "metadata_rows": [
                    {
                        "label": REFERENCE_LABELS.get(key, key.replace("_", " ").title()),
                        "values": values,
                    }
                    for key, values in (ocr_document.extracted_metadata or {}).items()
                ],
                "review_form": detail_view._review_form(request, ocr_document),
                "field_rows": detail_view._field_rows(ocr_document),
                "correction_history": ocr_document.corrections.select_related("corrected_by", "approved_by")[:20],
            })
            return render(request, "ocr/detail.html", context, status=400)

        try:
            update_request = stage_profile_update_from_ocr(
                ocr_document=ocr_document,
                account=form.cleaned_data["account"],
                actor=request.user,
                form=form,
            )
        except ValueError as exc:
            form.add_error(None, str(exc))
            context = detail_view._profile_update_context(request, ocr_document, proposal_form=form)
            context.update({
                "ocr_document": ocr_document,
                "metadata_rows": [
                    {
                        "label": REFERENCE_LABELS.get(key, key.replace("_", " ").title()),
                        "values": values,
                    }
                    for key, values in (ocr_document.extracted_metadata or {}).items()
                ],
                "review_form": detail_view._review_form(request, ocr_document),
                "field_rows": detail_view._field_rows(ocr_document),
                "correction_history": ocr_document.corrections.select_related("corrected_by", "approved_by")[:20],
            })
            return render(request, "ocr/detail.html", context, status=400)

        messages.success(
            request,
            f"OCR values were staged as profile update #{update_request.pk}. The official record remains unchanged until registrar approval.",
        )
        return redirect("ocr_detail", pk=ocr_document.pk)
