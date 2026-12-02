from django.db.models import Q
from django.utils import timezone

from apps.dashboard.models import Receipt
from apps.workforce.models import Midwife, NurseAide, NursingProfessional, PracticingLicenseRecord


HIGH_RISK_THRESHOLD = 70
MEDIUM_RISK_THRESHOLD = 40


def _clean(value):
    return " ".join(str(value or "").strip().split())


def _lower(value):
    return _clean(value).lower()


def _identifier_values(application):
    professional = application.professional
    payload = application.payload or {}
    values = {
        "registration_no": _clean(getattr(professional, "registration_no", "")),
        "registration_number": _clean(getattr(professional, "registration_number", "")),
        "provisional_licence_number": _clean(payload.get("provisional_licence_number")),
        "practitioner_number": _clean(payload.get("practitioner_number")),
    }
    return {key: value for key, value in values.items() if value}


def build_identity_assurance_review(application):
    professional = application.professional
    payload = application.payload or {}
    findings = []
    score = 0

    def add(code, severity, points, message, evidence=None):
        nonlocal score
        score += points
        findings.append({
            "code": code,
            "severity": severity,
            "points": points,
            "message": message,
            "evidence": evidence or {},
        })

    if not professional:
        add("missing_profile", "high", 100, "Application is not linked to a practitioner profile.")
        return _result(score, findings)

    for field, label in [
        ("first_name", "first name"),
        ("last_name", "surname"),
        ("date_of_birth", "date of birth"),
        ("gender", "gender"),
    ]:
        if not getattr(professional, field, None):
            add(f"missing_{field}", "high", 20, f"Missing {label}.")

    if not getattr(professional, "id_document_image", None):
        add("missing_identity_document", "high", 35, "No scanned ID document is attached to the applicant profile.")

    if not getattr(application, "paper_application", None):
        add("missing_signed_application", "high", 25, "Signed paper application is missing.")

    if not _clean(application.applicant_e_signature):
        add("missing_applicant_signature", "high", 20, "Applicant e-signature is missing.")

    if application.form_code == "NC2":
        _check_nc2_provisional_link(application, add)

    _check_duplicate_people(application, add)
    _check_receipts(application, add)
    _check_institution(application, add)

    if application.identity_verification_status == "rejected":
        add("identity_rejected", "high", 100, "Identity verification has been rejected.")

    return _result(score, findings)


def save_identity_assurance_review(application, *, actor=None, request=None):
    review = build_identity_assurance_review(application)
    status = application.identity_verification_status
    if review["risk_level"] == "high" and status == "pending":
        status = "manual_review"
    application.identity_risk_score = review["score"]
    application.identity_risk_snapshot = review
    application.identity_verification_status = status
    application.save(update_fields=[
        "identity_risk_score",
        "identity_risk_snapshot",
        "identity_verification_status",
    ])
    return review


def identity_assurance_errors(application):
    review = save_identity_assurance_review(application)
    errors = []
    if application.identity_verification_status == "rejected":
        errors.append("Identity verification has been rejected.")
    if review["risk_level"] == "high" and application.identity_verification_status != "verified":
        errors.append(
            "High-risk identity/fraud review must be resolved and marked verified before approval."
        )
    return errors


def mark_identity_verified(application, *, actor=None):
    review = build_identity_assurance_review(application)
    application.identity_verification_status = "verified"
    application.identity_verified_by = actor
    application.identity_verified_at = timezone.now()
    application.identity_risk_score = review["score"]
    application.identity_risk_snapshot = review
    application.save(update_fields=[
        "identity_verification_status",
        "identity_verified_by",
        "identity_verified_at",
        "identity_risk_score",
        "identity_risk_snapshot",
    ])
    return review


def _result(score, findings):
    if score >= HIGH_RISK_THRESHOLD:
        risk_level = "high"
    elif score >= MEDIUM_RISK_THRESHOLD:
        risk_level = "medium"
    else:
        risk_level = "low"
    return {
        "score": score,
        "risk_level": risk_level,
        "findings": findings,
        "reviewed_at": timezone.now().isoformat(),
        "high_risk_threshold": HIGH_RISK_THRESHOLD,
        "medium_risk_threshold": MEDIUM_RISK_THRESHOLD,
    }


def _check_nc2_provisional_link(application, add):
    identifiers = _identifier_values(application)
    provisional = identifiers.get("provisional_licence_number")
    if not provisional:
        add("missing_provisional_link", "high", 35, "NC2 full licence has no provisional licence number.")
        return

    linked = PracticingLicenseRecord.objects.filter(
        record_type__in=["provisional", "workforce_listing"],
    ).filter(
        Q(registration_no__iexact=provisional) | Q(practitioner_number__iexact=provisional)
    ).exists()
    if not linked:
        add(
            "unmatched_provisional_link",
            "high",
            35,
            "NC2 provisional licence number does not match an existing provisional record.",
            {"identifier": provisional},
        )


def _check_duplicate_people(application, add):
    professional = application.professional
    if not professional:
        return
    duplicate_models = [NursingProfessional, Midwife, NurseAide]
    for model in duplicate_models:
        duplicates = model.objects.filter(
            first_name__iexact=professional.first_name,
            last_name__iexact=professional.last_name,
            date_of_birth=professional.date_of_birth,
        )
        if isinstance(professional, model):
            duplicates = duplicates.exclude(pk=professional.pk)
        if duplicates.exists():
            add(
                "duplicate_name_dob",
                "high",
                45,
                "Another Nursing Council profile has the same name and date of birth.",
                {"model": model._meta.label, "duplicate_count": duplicates.count()},
            )

    identifiers = _identifier_values(application)
    for label, value in identifiers.items():
        matches = PracticingLicenseRecord.objects.filter(
            Q(registration_no__iexact=value) | Q(practitioner_number__iexact=value)
        )
        if matches.exists() and label not in {"provisional_licence_number"}:
            add(
                "identifier_already_exists",
                "high",
                45,
                "Submitted identifier already exists in imported/licence records.",
                {"identifier_field": label, "match_count": matches.count()},
            )


def _check_receipts(application, add):
    payload_receipt = _clean((application.payload or {}).get("official_receipt_number"))
    if payload_receipt:
        reused_payload_receipt = Receipt.objects.exclude(application=application).filter(
            Q(official_receipt_no__iexact=payload_receipt) | Q(receipt_number__iexact=payload_receipt)
        )
        if reused_payload_receipt.exists():
            add(
                "receipt_reused",
                "high",
                55,
                "Submitted receipt number is already linked to another receipt/application.",
                {"other_receipt_count": reused_payload_receipt.count()},
            )

    receipts = Receipt.objects.filter(application=application)
    if not receipts.exists():
        add("missing_receipt", "medium", 25, "No receipt is linked to the application.")
        return
    for receipt in receipts:
        values = [_clean(receipt.official_receipt_no), _clean(receipt.receipt_number)]
        values = [value for value in values if value]
        if not values:
            add("missing_receipt_number", "medium", 20, "Linked receipt has no official receipt number.")
            continue
        reused = Receipt.objects.exclude(pk=receipt.pk).filter(
            Q(official_receipt_no__in=values) | Q(receipt_number__in=values)
        )
        if reused.exists():
            add(
                "receipt_reused",
                "high",
                55,
                "Receipt number is already linked to another receipt/application.",
                {"receipt_id": receipt.pk, "other_receipt_count": reused.count()},
            )
        if receipt.status != "completed":
            add("receipt_not_verified", "medium", 25, "Linked receipt is not verified as completed.")


def _check_institution(application, add):
    payload = application.payload or {}
    institution = _clean(
        payload.get("institution_attended")
        or payload.get("institute_name")
        or payload.get("pg_institution")
    )
    if application.form_code in {"NC1", "NC2", "NC5"} and not institution:
        add("missing_institution", "medium", 15, "Training institution is not recorded.")
