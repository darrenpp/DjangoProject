"""Staff-controlled promotion helpers for Nursing analytics pathways.

The Nursing analytics workbook is evidence for review, rather than the live
registry.  These helpers reconcile facts only in memory using exact
registration identifiers, then prepare a staff-confirmed operational record.
They never write to the analytics snapshot.
"""

from __future__ import annotations

from datetime import date
import re

from django import forms
from django.db.models import Q
from django.forms import modelform_factory
from django.utils import timezone

from apps.dashboard.access import NURSING_COUNCIL_PROFESSIONAL_MODELS
from apps.dashboard.models import NursingLifecycleFact
from apps.workforce.models import (
    Cadre,
    DataImportBatch,
    Midwife,
    NurseAide,
    NursingProfessional,
    PracticingLicenseRecord,
)
from apps.workforce.services.reference_normalization import canonical_cadre_label


FULL_LICENCE_STAGE = "Full Licence"
ATP_STAGE = "Authority to Practice"
FULL_LICENCE_RECORD_TYPES = ("full", "full_approved")
PROMOTION_BATCH_NAME = "Staff-verified Nursing analytics pathway promotions"
PROMOTION_BATCH_KIND = "nursing_analytics_promotion"
PROMOTION_SHEET_NAME = "Analytics pathway promotion"

# These values occur in historic workbook rows when an identifier was not
# recorded.  They are data-quality markers, not practitioner identifiers.  In
# particular, thousands of ATP rows contain ``TBA`` and must never be joined
# into one person's lifecycle pathway.
_IDENTIFIER_PLACEHOLDERS = {
    "-",
    "—",
    "N/A",
    "NA",
    "NONE",
    "NULL",
    "UNKNOWN",
    "NOT AVAILABLE",
    "NOT APPLICABLE",
    "NOT CAPTURED",
    "TBA",
    "TBD",
}

_PROFESSIONAL_CONFIG = {
    "nursingprofessional": {
        "model": NursingProfessional,
        "slug": "nursingprofessional",
        "label": "Nursing Professional",
        "cadre_categories": {"nursing"},
        "extra_fields": ("qualification_level", "date_issued", "license_expiry_date"),
    },
    "midwife": {
        "model": Midwife,
        "slug": "midwife",
        "label": "Midwife",
        "cadre_categories": {"midwifery"},
        "extra_fields": ("qualification_level", "date_issued", "license_expiry_date"),
    },
    "nurseaide": {
        "model": NurseAide,
        "slug": "nurseaide",
        "label": "Nurse Aide",
        "cadre_categories": {"nursing"},
        "extra_fields": ("training_level", "employer"),
    },
}


def _normalised_identifier(value):
    return " ".join(str(value or "").upper().split())


def _is_usable_identifier(value):
    """Return whether a value can safely link two lifecycle source rows.

    Registration link keys use prefixes such as ``REG:`` and ``PRAC:``.  The
    underlying value still has to be an actual identifier, rather than a
    workbook placeholder such as ``PRAC:TBA``.
    """
    key = _normalised_identifier(value)
    if not key:
        return False
    identifier = key.split(":", 1)[-1].strip()
    if identifier in _IDENTIFIER_PLACEHOLDERS:
        return False
    # All supported Nursing Council registration and practitioner identifiers
    # contain a numeric component.  Requiring one prevents text placeholders
    # from being promoted into person links.
    return bool(re.search(r"\d", identifier))


def _uses_name_only_identity(fact):
    return "NAME ONLY" in _normalised_identifier(
        getattr(fact, "identity_confidence", "")
    )


def _identifier_values(facts):
    """Return exact registration/practitioner identifiers from fact rows.

    Names deliberately are not used for reconciliation.  A workbook can have
    multiple name keys for one person, as in the Full Licence / ATP split in
    the supplied example; an exact registration identifier is the evidence
    that can safely bridge those rows.
    """
    values = {}
    for fact in facts:
        for field_name in ("registration_no", "practitioner_no"):
            value = getattr(fact, field_name, "")
            key = _normalised_identifier(value)
            if _is_usable_identifier(value) and key not in values:
                values[key] = str(value).strip()
    return values


def _identifier_query(identifiers, field_names):
    query = Q()
    for value in identifiers:
        if not value:
            continue
        for field_name in field_names:
            query |= Q(**{f"{field_name}__iexact": value})
    return query


def _pathway_identity_query(fact):
    # A low-confidence, name-only group is useful for data-quality review but
    # is not reliable enough to join lifecycle records.  Start that pathway
    # from an actual identifier only, so that common placeholders cannot make
    # unrelated people appear as one lifecycle.
    if fact.person_group_key and not _uses_name_only_identity(fact):
        return Q(person_group_key=fact.person_group_key)
    if _is_usable_identifier(fact.registration_link_key):
        return Q(registration_link_key=fact.registration_link_key)
    if _is_usable_identifier(fact.registration_no):
        return (
            Q(registration_no=fact.registration_no)
            | Q(practitioner_no=fact.registration_no)
            | Q(registration_link_key=fact.registration_no)
        )
    if _is_usable_identifier(fact.practitioner_no):
        return (
            Q(practitioner_no=fact.practitioner_no)
            | Q(registration_no=fact.practitioner_no)
            | Q(registration_link_key=fact.practitioner_no)
        )
    return Q(pk=fact.pk)


def pathway_facts_for_fact(fact):
    """Return a safe, display-only lifecycle pathway queryset.

    High-confidence curated groups may supply the initial source evidence.
    Any additional rows must share a usable exact identifier.  Name-only
    groups and placeholders (for example ``TBA``) cannot expand a pathway.
    """
    queryset = NursingLifecycleFact.objects.filter(snapshot=fact.snapshot)
    identity_query = _pathway_identity_query(fact)
    grouped_facts = list(queryset.filter(identity_query).only("registration_no", "practitioner_no"))
    identifiers = _identifier_values(grouped_facts)
    if identifiers:
        identity_query |= _identifier_query(
            identifiers.values(),
            ("registration_no", "practitioner_no"),
        )
    return queryset.filter(identity_query).order_by("lifecycle_order", "cycle_year", "event_date", "record_id")


def _fact_sort_key(fact):
    event_date = getattr(fact, "event_date", None)
    cycle_year = getattr(fact, "cycle_year", None) or 0
    return (event_date or date(cycle_year or 1, 12, 31), cycle_year, getattr(fact, "pk", 0) or 0)


def _latest_fact(facts):
    return max(facts, key=_fact_sort_key) if facts else None


def _latest_verified_full_atp_pair(full_facts, atp_facts):
    """Return the newest chronological Full Licence / ATP fact pair.

    A linked analytics display can contain several registrations for the same
    person.  Operational evidence must never combine the newest Full Licence
    from one identifier with an ATP row from another.  Each returned pair
    therefore shares at least one exact registration or practitioner number.
    """
    candidates = []
    for full_fact in full_facts:
        full_identifiers = _identifier_values([full_fact])
        if not full_identifiers:
            continue
        for atp_fact in atp_facts:
            atp_identifiers = _identifier_values([atp_fact])
            shared_keys = set(full_identifiers) & set(atp_identifiers)
            if not shared_keys or _fact_sort_key(atp_fact) < _fact_sort_key(full_fact):
                continue
            candidates.append((full_fact, atp_fact, shared_keys))

    if not candidates:
        return None, None, set()

    full_fact, atp_fact, shared_keys = max(
        candidates,
        key=lambda candidate: (
            _fact_sort_key(candidate[1]),
            _fact_sort_key(candidate[0]),
            len(candidate[2]),
            tuple(sorted(candidate[2])),
        ),
    )
    return full_fact, atp_fact, shared_keys


def _target_config_for_cadre(cadre):
    label = canonical_cadre_label(cadre).lower()
    if "midwife" in label:
        return _PROFESSIONAL_CONFIG["midwife"]
    if "nurse aide" in label or "nurse-aide" in label:
        return _PROFESSIONAL_CONFIG["nurseaide"]
    return _PROFESSIONAL_CONFIG["nursingprofessional"]


def _source_value_for_shared_identifier(facts, shared_keys, fields):
    for fact in sorted(facts, key=_fact_sort_key, reverse=True):
        for field_name in fields:
            value = getattr(fact, field_name, "")
            if _normalised_identifier(value) in shared_keys:
                return str(value).strip()
    return ""


def _matching_professionals(identifier_values):
    query = _identifier_query(identifier_values, ("registration_no", "registration_number"))
    if not query:
        return []
    matches = []
    for config in _PROFESSIONAL_CONFIG.values():
        model = config["model"]
        for professional in model.objects.filter(query).select_related("cadre").order_by("pk"):
            matches.append({
                "object": professional,
                "model": model,
                "slug": config["slug"],
                "label": config["label"],
            })
    return matches


def _matching_atp_records(identifier_values):
    query = _identifier_query(identifier_values, ("registration_no", "practitioner_number"))
    if not query:
        return PracticingLicenseRecord.objects.none()
    return (
        PracticingLicenseRecord.objects.filter(
            query,
            record_type="practicing_license",
            target_model__in=NURSING_COUNCIL_PROFESSIONAL_MODELS,
        )
        .exclude(batch__source_kind="medical_board_workbook")
        .select_related("batch")
        .order_by("-record_year", "-issued_date", "-pk")
    )


def _matching_full_licence_records(identifier_values):
    query = _identifier_query(identifier_values, ("registration_no", "practitioner_number"))
    if not query:
        return PracticingLicenseRecord.objects.none()
    return (
        PracticingLicenseRecord.objects.filter(
            query,
            record_type__in=FULL_LICENCE_RECORD_TYPES,
            target_model__in=NURSING_COUNCIL_PROFESSIONAL_MODELS,
        )
        .exclude(batch__source_kind="medical_board_workbook")
        .select_related("batch")
        .order_by("-record_year", "-issued_date", "-pk")
    )


def operational_pathway_context(fact, pathway_facts):
    """Describe whether an exact Full Licence -> ATP operational action is safe."""
    facts = list(pathway_facts)
    full_facts = [item for item in facts if item.lifecycle_stage == FULL_LICENCE_STAGE]
    atp_facts = [item for item in facts if item.lifecycle_stage == ATP_STAGE]
    full_identifiers = _identifier_values(full_facts)
    atp_identifiers = _identifier_values(atp_facts)
    all_shared_keys = set(full_identifiers) & set(atp_identifiers)
    latest_full, latest_atp, shared_keys = _latest_verified_full_atp_pair(
        full_facts,
        atp_facts,
    )
    shared_values = [
        full_identifiers[key]
        for key in sorted(shared_keys)
        if full_identifiers.get(key)
    ]

    reasons = []
    if not full_facts:
        reasons.append("A Full Licence record is required before an operational ATP record can be maintained.")
    if not atp_facts:
        reasons.append("An Authority to Practice record is required before an operational record can be maintained.")
    if full_facts and atp_facts and not all_shared_keys:
        reasons.append("The Full Licence and ATP rows do not share an exact registration or practitioner number.")
    if full_facts and atp_facts and all_shared_keys and not shared_keys:
        reasons.append("No Full Licence and ATP pair shares an exact identifier in chronological order; source review is required.")

    eligible = not reasons
    target_config = _target_config_for_cadre(
        (latest_atp.cadre if latest_atp else "")
        or (_latest_fact(full_facts).cadre if full_facts else "")
    )
    professional_matches = _matching_professionals(shared_values) if eligible else []
    atp_records = _matching_atp_records(shared_values) if eligible else PracticingLicenseRecord.objects.none()
    # Full Licence evidence may be corrected even if the later ATP source
    # cannot yet be reconciled.  It is still matched only by an exact Full
    # Licence identifier and remains separate from the source snapshot.
    full_licence_records = _matching_full_licence_records(full_identifiers.values())
    promotion_full_licence_records = (
        _matching_full_licence_records(shared_values)
        if eligible else PracticingLicenseRecord.objects.none()
    )
    return {
        "eligible": eligible,
        "reasons": reasons,
        "facts": facts,
        "full_facts": full_facts,
        "atp_facts": atp_facts,
        "latest_full_fact": latest_full,
        "latest_atp_fact": latest_atp,
        "shared_identifier_keys": shared_keys,
        "shared_identifier_values": shared_values,
        "is_registration_reconciled": len({item.person_group_key for item in facts if item.person_group_key}) > 1 and bool(shared_keys),
        "target_config": target_config,
        "professional_matches": professional_matches,
        "full_licence_records": full_licence_records,
        "promotion_full_licence_records": promotion_full_licence_records,
        "atp_records": atp_records,
    }


def _split_full_name(value):
    parts = [part for part in str(value or "").split() if part]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def _gender_value(value):
    text = str(value or "").strip().lower()
    if text in {"m", "male"}:
        return "Male"
    if text in {"f", "female"}:
        return "Female"
    return ""


def _applicant_type_for_fact(fact):
    label = str(getattr(fact, "nationality_group", "") or "").lower()
    return "overseas" if any(token in label for token in ("overseas", "foreign", "international")) else "national"


def promotion_initial_values(context):
    full_fact = context["latest_full_fact"]
    atp_fact = context["latest_atp_fact"]
    source_fact = atp_fact or full_fact
    name_source = (full_fact.full_name if full_fact else "") or (atp_fact.full_name if atp_fact else "")
    first_name, last_name = _split_full_name(name_source)
    shared_keys = context["shared_identifier_keys"]
    paired_facts = [item for item in (full_fact, atp_fact) if item]
    registration_no = _source_value_for_shared_identifier(
        paired_facts, shared_keys, ("registration_no",)
    )
    registration_number = _source_value_for_shared_identifier(
        paired_facts, shared_keys, ("practitioner_no",)
    )
    if _normalised_identifier(registration_number) == _normalised_identifier(registration_no):
        registration_number = ""
    cadre_name = canonical_cadre_label(
        (atp_fact.cadre if atp_fact else "") or (full_fact.cadre if full_fact else "")
    )
    cadre = Cadre.objects.filter(name__iexact=cadre_name).order_by("name").first() if cadre_name else None
    values = {
        "first_name": first_name,
        "last_name": last_name,
        "applicant_type": _applicant_type_for_fact(source_fact),
        "registration_no": registration_no,
        "registration_number": registration_number,
        "gender": _gender_value(getattr(source_fact, "sex", "")),
        "date_of_birth": getattr(source_fact, "dob", None),
        "nationality": getattr(source_fact, "country", "") or "",
        "province": getattr(atp_fact, "province", "") or getattr(full_fact, "province", "") or "",
        "cadre": cadre,
        "is_active": True,
    }
    config = context["target_config"]
    if "qualification_level" in config["extra_fields"]:
        values["qualification_level"] = getattr(full_fact, "formal_qualification", "") or ""
        values["date_issued"] = getattr(full_fact, "event_date", None)
    if "training_level" in config["extra_fields"]:
        values["training_level"] = getattr(full_fact, "formal_qualification", "") or ""
        values["employer"] = getattr(atp_fact, "facility", "") or ""
    return values


def build_operational_professional_form(context, *args, **kwargs):
    """Build the small, staff-confirmed professional record form for a pathway."""
    config = context["target_config"]
    fields = [
        "first_name",
        "middle_name",
        "last_name",
        "applicant_type",
        "registration_no",
        "registration_number",
        "gender",
        "date_of_birth",
        "nationality",
        "province",
        "cadre",
        "is_active",
        *config["extra_fields"],
    ]
    form_class = modelform_factory(config["model"], fields=fields)

    class OperationalProfessionalForm(form_class):
        confirm_operational_entry = forms.BooleanField(
            required=True,
            label="I have verified the Full Licence and ATP source records and approve this operational registry entry.",
        )

        def __init__(self, *form_args, **form_kwargs):
            super().__init__(*form_args, **form_kwargs)
            if "cadre" in self.fields:
                self.fields["cadre"].queryset = Cadre.objects.filter(
                    category__in=config["cadre_categories"],
                ).order_by("name")
            for field in self.fields.values():
                if isinstance(field.widget, forms.CheckboxInput):
                    field.widget.attrs["class"] = "form-check-input"
                else:
                    field.widget.attrs["class"] = "form-control"
                if isinstance(field, forms.DateField):
                    field.widget = forms.DateInput(
                        format="%Y-%m-%d",
                        attrs={**field.widget.attrs, "type": "date", "autocomplete": "off"},
                    )
                    field.input_formats = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")

        def clean(self):
            cleaned_data = super().clean()
            verified_identifiers = {
                _normalised_identifier(value)
                for value in context["shared_identifier_values"]
                if value
            }
            identifiers = {
                field_name: cleaned_data.get(field_name, "")
                for field_name in ("registration_no", "registration_number")
            }
            supplied_identifiers = {
                field_name: value
                for field_name, value in identifiers.items()
                if _normalised_identifier(value)
            }
            if not supplied_identifiers:
                self.add_error(
                    "registration_no",
                    "Provide the exact registration or practitioner identifier shared by the verified Full Licence and ATP records.",
                )
            for field_name, value in supplied_identifiers.items():
                if _normalised_identifier(value) not in verified_identifiers:
                    self.add_error(
                        field_name,
                        "Use an exact registration or practitioner identifier shared by the verified Full Licence and ATP records.",
                    )
            return cleaned_data

    kwargs.setdefault("initial", promotion_initial_values(context))
    return OperationalProfessionalForm(*args, **kwargs)


def _promotion_batch():
    batch, _created = DataImportBatch.objects.get_or_create(
        source_file_name=PROMOTION_BATCH_NAME,
        source_kind=PROMOTION_BATCH_KIND,
        defaults={
            "source_file_path": "staff-verified-analytics-pathway",
            "status": "completed",
            "total_sheets": 1,
            "processed_sheets": 1,
            "completed_at": timezone.now(),
        },
    )
    return batch


def _promotion_record_defaults(context, professional, source_fact, *, record_type):
    full_fact = context["latest_full_fact"]
    atp_fact = context["latest_atp_fact"]
    source_facts = [item for item in (full_fact, atp_fact) if item]
    full_fact_ids = [full_fact.pk] if full_fact else []
    atp_fact_ids = [atp_fact.pk] if atp_fact else []
    is_atp = record_type == "practicing_license"
    return {
        "target_model": professional._meta.model_name,
        "record_year": source_fact.cycle_year,
        "full_name": str(professional),
        "first_name": getattr(professional, "first_name", ""),
        "last_name": getattr(professional, "last_name", ""),
        "gender": getattr(professional, "gender", "") or "",
        "date_of_birth": getattr(professional, "date_of_birth", None),
        "registration_no": getattr(professional, "registration_no", "") or "",
        "practitioner_number": getattr(professional, "registration_number", "") or "",
        "applicant_type": getattr(professional, "applicant_type", "") or "",
        "nationality": getattr(professional, "nationality", "") or "",
        "qualification_name": getattr(professional, "qualification_level", "") or getattr(professional, "training_level", "") or "",
        "category": canonical_cadre_label(source_fact.cadre or full_fact.cadre),
        "institution_name": full_fact.institution or source_fact.institution or "",
        "workplace_address": atp_fact.facility if is_atp and atp_fact else source_fact.facility or "",
        "province": source_fact.province or full_fact.province or "",
        "issued_date": source_fact.event_date,
        "reference_number": source_fact.record_id,
        "raw_payload": {
            "_nursing_analytics_promotion": {
                "snapshot_id": source_fact.snapshot_id,
                "snapshot_hash": source_fact.snapshot.source_file_hash,
                "licence_stage": source_fact.lifecycle_stage,
                "full_licence_fact_ids": full_fact_ids,
                "atp_fact_ids": atp_fact_ids,
                "shared_registration_identifiers": context["shared_identifier_values"],
                "source_record_ids": [item.record_id for item in source_facts],
            },
        },
    }


def ensure_staff_verified_full_licence_record(context, professional):
    """Create exactly one auditable Full Licence evidence row when needed."""
    existing = context["promotion_full_licence_records"].first()
    if existing:
        return existing, False

    full_fact = context["latest_full_fact"]
    record, created = PracticingLicenseRecord.objects.get_or_create(
        batch=_promotion_batch(),
        source_sheet_name=PROMOTION_SHEET_NAME,
        source_row=full_fact.pk,
        record_type="full_approved",
        defaults=_promotion_record_defaults(
            context,
            professional,
            full_fact,
            record_type="full_approved",
        ),
    )
    return record, created


def ensure_staff_verified_atp_record(context, professional):
    """Create exactly one auditable ATP evidence row when no live row exists."""
    existing = context["atp_records"].first()
    if existing:
        return existing, False

    atp_fact = context["latest_atp_fact"]
    record, created = PracticingLicenseRecord.objects.get_or_create(
        batch=_promotion_batch(),
        source_sheet_name=PROMOTION_SHEET_NAME,
        source_row=atp_fact.pk,
        record_type="practicing_license",
        defaults=_promotion_record_defaults(
            context,
            professional,
            atp_fact,
            record_type="practicing_license",
        ),
    )
    return record, created


def promotion_audit_values(
    context,
    professional,
    full_licence_record,
    full_licence_record_created,
    atp_record,
    atp_record_created,
):
    full_fact = context["latest_full_fact"]
    atp_fact = context["latest_atp_fact"]
    return {
        "professional_id": professional.pk,
        "professional_model": professional._meta.model_name,
        "full_licence_record_id": full_licence_record.pk,
        "full_licence_record_created": full_licence_record_created,
        "atp_record_id": atp_record.pk,
        "atp_record_created": atp_record_created,
        "snapshot_id": atp_fact.snapshot_id,
        "full_licence_fact_ids": [full_fact.pk],
        "atp_fact_ids": [atp_fact.pk],
        "shared_registration_identifiers": context["shared_identifier_values"],
    }
