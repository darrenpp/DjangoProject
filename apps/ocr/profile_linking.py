"""Conservative OCR-to-profile matching and review-gated update staging."""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.dashboard.access import professional_domain
from apps.documents.models import DocumentAuditEvent
from apps.workforce.models import (
    CommunityHealthWorker,
    HealthStudent,
    MedicalDoctor,
    Midwife,
    NurseAide,
    NursingProfessional,
    ProfessionalProfileUpdateRequest,
)


REFERENCE_KEYS = ("registration_numbers", "practitioner_numbers", "license_numbers", "atp_numbers")
PROFILE_MODELS = (
    NursingProfessional,
    Midwife,
    NurseAide,
    HealthStudent,
    MedicalDoctor,
    CommunityHealthWorker,
)


@dataclass(frozen=True)
class ExistingAccountMatch:
    account: User
    method: str


def _clean(value):
    return " ".join(str(value or "").split())


def _phone(value):
    return "".join(char for char in str(value or "") if char.isdigit())


def _labelled_value(text, labels, *, email=False):
    for label in labels:
        match = re.search(rf"(?im)^\s*{label}\s*[:#-]\s*([^\r\n]+)", text or "")
        if match:
            return _clean(match.group(1))
    if email:
        match = re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text or "", re.I)
        return match.group(0) if match else ""
    return ""


def extract_profile_update_candidates(text):
    """Extract only non-identity, labelled fields for a reviewer to consider."""

    email = _labelled_value(text, (r"(?:professional\s+)?e-?mail(?:\s+address)?",), email=True)
    phone_source = _labelled_value(text, (r"(?:primary\s+|mobile\s+)?(?:phone|contact)(?:\s+number)?",))
    phone_match = re.search(r"\+?[0-9][0-9\s()\-]{5,}[0-9]", phone_source)
    values = {
        "primary_phone": _clean(phone_match.group(0)) if phone_match else "",
        "email": email,
        "province": _labelled_value(text, (r"(?:province|region)",)),
        "employer_name": _labelled_value(text, (r"(?:employer|employing\s+(?:organisation|organization))",)),
        "workplace_name": _labelled_value(text, (r"(?:current\s+)?(?:workplace|place\s+of\s+work|facility)",)),
        "position_title": _labelled_value(text, (r"(?:position|job\s+title|designation)",)),
        "qualification_name": _labelled_value(text, (r"(?:qualification|degree|credential)",)),
        "institution_name": _labelled_value(text, (r"(?:institution|training\s+(?:institution|college)|university)",)),
        "specialty": _labelled_value(text, (r"(?:specialty|speciality)",)),
    }
    return {key: value for key, value in values.items() if value}


def _identifiers(ocr_document):
    metadata = ocr_document.extracted_metadata or {}
    return {
        _clean(value).upper()
        for key in REFERENCE_KEYS
        for value in (metadata.get(key, []) or [])
        if _clean(value)
    }


def _linked_accounts():
    return User.objects.filter(
        professional_record_status="linked",
        professional_content_type__isnull=False,
        professional_object_id__isnull=False,
    ).select_related("professional_content_type")


def _professional_accounts_for_identifiers(identifiers):
    """Resolve linked registry records by identifier without name matching."""

    if not identifiers:
        return []
    accounts = []
    for model in PROFILE_MODELS:
        identifier_filter = Q()
        for identifier in identifiers:
            identifier_filter |= Q(registration_no__iexact=identifier) | Q(registration_number__iexact=identifier)
        professional_ids = model.objects.filter(identifier_filter).values_list("pk", flat=True)
        content_type = ContentType.objects.get_for_model(model)
        accounts.extend(
            _linked_accounts().filter(
                professional_content_type=content_type,
                professional_object_id__in=professional_ids,
            )
        )
    return accounts


def _add_match(matches, account, method, document_scope):
    professional = getattr(account, "professional_record", None)
    scope = professional_domain(professional)
    if professional is None or scope not in {"nursing", "medical"}:
        return
    if document_scope in {"nursing", "medical"} and document_scope != scope:
        return
    matches.setdefault(account.pk, ExistingAccountMatch(account, method))


def existing_account_matches_for(ocr_document):
    """Find linked accounts only by strong identifiers, exact email or exact phone."""

    scope = ocr_document.effective_office_scope
    matches = {}
    identifiers = _identifiers(ocr_document)
    for identifier in identifiers:
        accounts = _linked_accounts().filter(
            Q(registration_number__iexact=identifier) | Q(license_number__iexact=identifier)
        )
        for account in accounts:
            _add_match(matches, account, "account registration or licence identifier", scope)

    # Account fields can be incomplete; also compare linked registry records
    # without relying on a name match or loading every account.
    for account in _professional_accounts_for_identifiers(identifiers):
        _add_match(matches, account, "registry registration or licence identifier", scope)

    proposed = ocr_document.proposed_profile_changes or {}
    email = _clean(proposed.get("email")).lower()
    if email:
        for account in _linked_accounts().filter(email__iexact=email):
            _add_match(matches, account, "exact account email", scope)
    phone = _phone(proposed.get("primary_phone"))
    if len(phone) >= 7:
        for account in _linked_accounts().filter(phone__endswith=phone[-7:])[:50]:
            if _phone(account.phone) == phone:
                _add_match(matches, account, "exact account phone", scope)
    return sorted(matches.values(), key=lambda item: (item.account.get_full_name().lower(), item.account.username.lower()))


def refresh_existing_account_suggestion(ocr_document):
    if ocr_document.profile_update_request_id:
        return existing_account_matches_for(ocr_document)
    ocr_document.proposed_profile_changes = extract_profile_update_candidates(ocr_document.extracted_text)
    matches = existing_account_matches_for(ocr_document)
    fields = ["proposed_profile_changes", "matched_user", "match_method", "match_status", "matched_at"]
    if len(matches) == 1:
        ocr_document.matched_user = matches[0].account
        ocr_document.match_method = matches[0].method
        ocr_document.match_status = "suggested"
        ocr_document.matched_at = timezone.now()
    else:
        ocr_document.matched_user = None
        ocr_document.match_method = ""
        ocr_document.match_status = "unmatched"
        ocr_document.matched_at = None
    ocr_document.save(update_fields=fields)
    return matches


def stage_profile_update_from_ocr(*, ocr_document, account, actor, form):
    """Create an existing review request; never modify a legal record directly."""

    if not form.is_valid():
        raise ValueError("A valid OCR profile-update proposal is required.")
    professional = getattr(account, "professional_record", None)
    scope = professional_domain(professional)
    if account.professional_record_status != "linked" or not professional or scope not in {"nursing", "medical"}:
        raise ValueError("Choose a verified account linked to the appropriate regulatory record.")
    if account.pk not in {match.account.pk for match in existing_account_matches_for(ocr_document)}:
        raise ValueError("The selected account is no longer a safe OCR match for this document.")

    with transaction.atomic():
        document = type(ocr_document).objects.select_for_update().get(pk=ocr_document.pk)
        if document.profile_update_request_id:
            raise ValueError("This OCR document is already linked to a staged profile update.")
        if document.effective_office_scope in {"nursing", "medical"} and document.effective_office_scope != scope:
            raise ValueError("The selected account is outside this OCR document's office scope.")
        request_obj = ProfessionalProfileUpdateRequest.objects.create(
            content_type=ContentType.objects.get_for_model(professional, for_concrete_model=False),
            object_id=professional.pk,
            office_scope=scope,
            update_type=form.cleaned_data["update_type"],
            proposed_changes=form.proposed_changes(),
            reason="Proposed from OCR; Registrar evidence review and approval are required before the official record changes.",
            requested_by=actor,
        )
        document.matched_user = account
        document.profile_update_request = request_obj
        document.match_status = "staged"
        document.match_method = next((match.method for match in existing_account_matches_for(document) if match.account.pk == account.pk), "reviewed OCR account match")
        document.matched_at = timezone.now()
        document.save(update_fields=["matched_user", "profile_update_request", "match_status", "match_method", "matched_at"])
        if document.document_version:
            DocumentAuditEvent.objects.create(
                document=document.document_version.document,
                version=document.document_version,
                user=actor,
                event_type="linked",
                details={"ocr_document_id": document.pk, "profile_update_request_id": request_obj.pk, "account_id": account.pk, "office_scope": scope, "update_type": request_obj.update_type},
            )
    return request_obj
