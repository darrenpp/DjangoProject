import re

from django.db import transaction
from django.db.models import Q

from apps.dashboard.models import NursingLifecycleFact, RegistryArchiveRecord
from apps.workforce.models import NursingIdentifierSequence, PracticingLicenseRecord
from apps.workforce.services.practitioner_numbers import allocate_practitioner_number


IDENTIFIER_PATTERN = re.compile(r"^\s*([A-Za-z]+)\s*[-/ ]*\s*(\d+)\s*$")
DEFAULT_SEPARATOR = " "


class NursingIdentifierConfigurationError(ValueError):
    pass


def normalize_nursing_identifier(value):
    value = str(value or "").strip()
    match = IDENTIFIER_PATTERN.match(value)
    if not match:
        return value
    return format_nursing_identifier(match.group(1).upper(), int(match.group(2)))


def format_nursing_identifier(prefix, number):
    return f"{prefix.upper()}{DEFAULT_SEPARATOR}{int(number)}"


def infer_full_licence_registration_prefix(application):
    payload = application.payload or {}
    explicit_prefix = str(payload.get("registration_prefix") or "").strip().upper()
    if explicit_prefix:
        return explicit_prefix

    text = " ".join(
        str(value or "")
        for value in (
            payload.get("qualification_name"),
            payload.get("qualification_level"),
            payload.get("program_completed"),
            getattr(application.professional, "qualification_level", ""),
            getattr(application.professional, "cadre", ""),
            payload.get("nursing_categories"),
        )
    ).upper()

    if "POST" in text and "GRAD" in text:
        return "PG"
    if "DIPLOMA" in text and "GENERAL" in text and "NURS" in text:
        return "DGN"
    if "BACHELOR" in text and "GENERAL" in text and "NURS" in text:
        return "BGN"
    return "GD"


def allocate_nursing_identifier(*, sequence_type, prefix):
    prefix = str(prefix or "").strip().upper()
    if not prefix:
        raise NursingIdentifierConfigurationError("A Nursing Council identifier prefix is required.")

    with transaction.atomic():
        sequence = (
            NursingIdentifierSequence.objects.select_for_update()
            .filter(sequence_type=sequence_type, prefix=prefix, is_active=True)
            .first()
        )
        if not sequence:
            raise NursingIdentifierConfigurationError(
                f"Nursing Council {sequence_type} sequence '{prefix}' is not configured."
            )

        number = sequence.next_number
        while _identifier_exists(sequence_type, prefix, number):
            number += 1

        sequence.next_number = number + 1
        sequence.save(update_fields=["next_number", "updated_at"])
    return format_nursing_identifier(prefix, number)


def ensure_full_licence_identifiers(application):
    professional = application.professional
    if not professional:
        return {}

    assigned = {}
    registration_number = normalize_nursing_identifier(
        getattr(professional, "registration_no", "") or ""
    )
    if not registration_number:
        prefix = infer_full_licence_registration_prefix(application)
        registration_number = allocate_nursing_identifier(
            sequence_type="registration",
            prefix=prefix,
        )
        professional.registration_no = registration_number
        assigned["registration_no"] = registration_number

    practitioner_number = normalize_nursing_identifier(
        getattr(professional, "registration_number", "") or ""
    )
    if not practitioner_number:
        approved_or_submitted = application.approved_date or application.submitted_date
        practitioner_number = allocate_practitioner_number(
            regulatory_scope="nursing",
            year=approved_or_submitted.year if approved_or_submitted else None,
        )
        professional.registration_number = practitioner_number
        assigned["registration_number"] = practitioner_number

    if assigned:
        professional.save(update_fields=[*assigned.keys(), "updated_at"])
    return assigned


def _identifier_exists(sequence_type, prefix, number):
    value = format_nursing_identifier(prefix, number)
    compact = value.replace(" ", "")
    variants = {value, compact, f"{prefix}-{number}", f"{prefix}- {number}", f"{prefix}{number}"}

    if sequence_type == "registration":
        imported_query = Q(registration_no__in=variants)
        analytics_query = Q(registration_no__in=variants)
    else:
        imported_query = Q(practitioner_number__in=variants)
        analytics_query = Q(practitioner_no__in=variants)

    return (
        PracticingLicenseRecord.objects.filter(imported_query).exists()
        or NursingLifecycleFact.objects.filter(analytics_query).exists()
        or RegistryArchiveRecord.objects.filter(
            Q(registration_no__in=variants) | Q(practitioner_number__in=variants)
        ).exists()
    )
