"""Preview-only structural analysis for unfamiliar CSV and workbook imports.

This module never imports Django models or writes source values.  Its output is
limited to headers, recognised regulatory labels, counts and a review-gated
mapping proposal.
"""

from __future__ import annotations

from hashlib import sha256
import json
import re


SCHEMA_VERSION = "1.1"
PROFILE_VERSION = "1.0"


def normalise_label(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")


def _display(value):
    return re.sub(r"\s+", " ", str(value or "").strip())[:160]


SCOPE_SIGNALS = {
    "nursing": {"nursing_council": 12, "nursing": 4, "registered_nurse": 7, "midwife": 6, "nurse_aide": 7, "graduand": 5},
    "medical": {"medical_board": 12, "medical": 3, "medical_doctor": 8, "doctor": 6, "specialty": 6, "community_health_worker": 8, "health_extension_officer": 7, "chw": 8},
}
FORM_CODE_SCOPES = {**{code: "nursing" for code in ("NC1", "NC2", "NC3", "NC4", "NC5", "NC6", "NC7", "NC8", "NC9", "NC10", "NC11", "G1", "G2", "G3", "G4", "G5", "G6", "G7")}, **{code: "medical" for code in ("MD1", "MD2", "HEO1", "CHW1", "MBSP", "MBRN", "MBAC", "MBPF", "MBTC")}}
FORM_CODE_TARGETS = {"MD1": "medicaldoctor", "MD2": "medicaldoctor", "HEO1": "alliedhealth", "CHW1": "communityhealthworker", "MBSP": "medicaldoctor", "MBRN": "medicaldoctor", "MBAC": "facility", "MBPF": "facility", "MBTC": "traininginstitution", "NC1": "nursingprofessional", "NC2": "nursingprofessional", "NC3": "nursingprofessional", "NC4": "nursingprofessional", "NC5": "nursingprofessional", "NC6": "nursingprofessional", "NC7": "midwife", "NC8": "nursingprofessional", "NC9": "nursingprofessional", "NC10": "nursingprofessional", "NC11": "nursingprofessional", "G1": "healthstudent", "G2": "healthstudent", "G3": "healthstudent", "G4": "nursingprofessional", "G5": "midwife", "G6": "healthstudent", "G7": "healthstudent"}

BASE_FIELDS = {"title", "first_name", "middle_name", "last_name", "applicant_type", "registration_no", "registration_number", "gender", "date_of_birth", "marital_status", "nationality", "primary_phone", "email", "full_address", "province", "cadre", "qualification_level", "date_issued", "license_expiry_date"}
TARGETS = {
    "nursingprofessional": ("nursing", {"nursing_professional": 10, "registered_nurse": 9, "nurse": 4}, BASE_FIELDS),
    "midwife": ("nursing", {"midwife": 12, "midwifery": 10}, BASE_FIELDS),
    "nurseaide": ("nursing", {"nurse_aide": 12, "nurseaide": 12}, BASE_FIELDS | {"training_level", "employer"}),
    "healthstudent": ("nursing", {"health_student": 12, "graduand": 10, "student_nurse": 10}, BASE_FIELDS | {"program", "institution", "expected_graduation_date", "is_graduate"}),
    "medicaldoctor": ("medical", {"medical_doctor": 12, "doctor": 10, "physician": 10, "specialist": 9, "specialty": 9}, BASE_FIELDS | {"specialty"}),
    "communityhealthworker": ("medical", {"community_health_worker": 12, "chw": 12}, BASE_FIELDS | {"community_id", "training_level"}),
    "alliedhealth": ("medical", {"allied_health": 12, "health_extension_officer": 12, "heo": 10}, BASE_FIELDS),
    "facility": ("medical", {"facility": 9, "accreditation": 8, "private_facility": 10}, {"name", "code", "type", "ownership", "level", "location"}),
    "traininginstitution": ("medical", {"training_institution": 12, "training_college": 12}, {"name", "type", "ownership", "location_name", "registration_status", "regulatory_body_name", "country", "source_reference"}),
}

FIELD_ALIASES = {
    "title": {"title", "honorific"}, "first_name": {"first_name", "first_names", "given_name", "given_names", "forename"}, "middle_name": {"middle_name", "middle_names"}, "last_name": {"last_name", "surname", "family_name", "family_names"}, "applicant_type": {"applicant_type", "application_type"}, "registration_no": {"registration_no", "registration_number_on_certificate", "practitioner_no", "practitioner_number", "licence_no", "license_no", "provisional_registration", "provisional_registration_no", "full_registration", "full_registration_no"}, "registration_number": {"registration_number", "board_registration_number"}, "gender": {"gender", "sex"}, "date_of_birth": {"date_of_birth", "dob", "birth_date"}, "marital_status": {"marital_status"}, "nationality": {"nationality", "citizenship"}, "primary_phone": {"primary_phone", "phone", "mobile", "mobile_phone", "telephone", "contact_number"}, "email": {"email", "email_address"}, "full_address": {"full_address", "residential_address", "postal_address", "address"}, "province": {"province", "province_name"}, "cadre": {"cadre", "professional_cadre"}, "qualification_level": {"qualification_level", "qualification"}, "date_issued": {"date_issued", "issue_date", "licence_issue_date", "license_issue_date"}, "license_expiry_date": {"license_expiry_date", "licence_expiry_date", "expiry_date", "expiration_date"}, "specialty": {"specialty", "speciality", "medical_specialty", "medical_speciality"}, "community_id": {"community_id", "community_identifier", "chw_id"}, "training_level": {"training_level"}, "employer": {"employer", "employing_organisation", "employing_organization"}, "program": {"program", "programme", "course"}, "institution": {"institution", "training_institution", "school"}, "expected_graduation_date": {"expected_graduation_date", "graduation_date", "expected_completion_date"}, "is_graduate": {"is_graduate", "graduate_status"}, "name": {"facility_name", "institution_name", "organisation_name", "organization_name"}, "code": {"facility_code", "institution_code", "code"}, "type": {"facility_type", "institution_type", "organisation_type", "organization_type"}, "ownership": {"ownership", "owner_type"}, "level": {"facility_level", "level"}, "location": {"location", "facility_location"}, "location_name": {"location_name", "institution_location"}, "registration_status": {"registration_status", "accreditation_status"}, "regulatory_body_name": {"regulatory_body", "regulatory_body_name"}, "country": {"country"}, "source_reference": {"source_reference", "source_ref", "source_file_reference"},
}
SAFE_CLASSIFICATION_HEADERS = {"form_code", "cadre", "professional_category", "profession", "occupation", "record_type", "applicant_type", "office_scope", "regulatory_body"}


def schema_fingerprint(headers, *, sheet_name=""):
    payload = {"sheet": normalise_label(sheet_name), "headers": [normalise_label(header) for header in headers]}
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def recognised_structural_tokens(values):
    known = set(FORM_CODE_SCOPES)
    for signals in SCOPE_SIGNALS.values():
        known.update(signals)
    for _, tokens, _ in TARGETS.values():
        known.update(tokens)
    result = set()
    for value in values:
        token = normalise_label(value)
        if token.upper() in FORM_CODE_SCOPES:
            result.add(token.upper())
        result.update(marker for marker in known if marker == token or marker in token)
    return result


def classification_tokens_from_rows(rows):
    values = []
    for row in rows:
        for key, value in row.items():
            if normalise_label(key) in SAFE_CLASSIFICATION_HEADERS:
                values.append(value)
    return recognised_structural_tokens(values)


def _tokens(headers, sheet_name, source_name, observed):
    return {normalise_label(value) for value in [*headers, sheet_name, source_name, *observed] if normalise_label(value)}


def classify_scope(headers, *, sheet_name="", source_name="", observed_tokens=()):
    tokens = _tokens(headers, sheet_name, source_name, observed_tokens)
    scores = {scope: 0 for scope in SCOPE_SIGNALS}
    for token in tokens:
        if token.upper() in FORM_CODE_SCOPES:
            scores[FORM_CODE_SCOPES[token.upper()]] += 12
        for scope, signals in SCOPE_SIGNALS.items():
            scores[scope] += sum(weight for marker, weight in signals.items() if marker == token or marker in token)
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    scope, score = ranked[0]
    margin = score - ranked[1][1]
    evidence = sorted(recognised_structural_tokens(tokens))
    if score < 7 or margin < 4:
        return {"scope": "unclassified", "confidence": 0.0, "scores": scores, "evidence": evidence, "reason": "Scope is missing or conflicts with another regulatory body; manual classification is required."}
    return {"scope": scope, "confidence": round(min(.99, .55 + score / 32 + min(margin, 12) / 80), 2), "scores": scores, "evidence": evidence, "reason": "Scope was inferred from structural labels and recognised form/cadre tokens only."}


def classify_target_model(scope, tokens):
    if scope not in {"nursing", "medical"}:
        return {"target_model": "", "confidence": 0.0, "scores": {}, "reason": "No target model is proposed until an authorised office scope is identified."}
    scores = {}
    for name, (target_scope, signals, _) in TARGETS.items():
        if target_scope != scope:
            continue
        scores[name] = sum((14 if FORM_CODE_TARGETS.get(token.upper()) == name else 0) + sum(weight for marker, weight in signals.items() if marker == token or marker in token) for token in tokens)
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    name, score = ranked[0]
    if score < 5 or score - (ranked[1][1] if len(ranked) > 1 else 0) < 3:
        return {"target_model": "", "confidence": 0.0, "scores": scores, "reason": "Record type is ambiguous; do not align rows to a database model without review."}
    return {"target_model": name, "confidence": round(min(.99, .55 + score / 30), 2), "scores": scores, "reason": "Target model was inferred from structural labels and recognised form/cadre tokens only."}


def propose_field_mappings(headers, target_model):
    definition = TARGETS.get(target_model)
    if not definition:
        return {"mappings": [], "unmapped_headers": [_display(header) for header in headers], "conflicts": []}
    allowed = definition[2]
    mappings, unmapped, conflicts, sources = [], [], [], {}
    for header in headers:
        source_key = normalise_label(header)
        candidates = [field for field, aliases in FIELD_ALIASES.items() if field in allowed and source_key in aliases]
        if len(candidates) != 1:
            unmapped.append(_display(header))
            continue
        field = candidates[0]
        sources.setdefault(field, []).append(_display(header))
        mappings.append({"source_header": _display(header), "source_key": source_key, "target_field": field, "confidence": .99 if source_key == field else .93, "match_type": "approved_alias"})
    duplicates = {field for field, labels in sources.items() if len(labels) > 1}
    for field in duplicates:
        conflicts.append({"target_field": field, "source_headers": sources[field], "reason": "More than one source column maps to this database field; reviewer selection is required."})
    return {"mappings": [mapping for mapping in mappings if mapping["target_field"] not in duplicates], "unmapped_headers": unmapped, "conflicts": conflicts}


def _approved_mappings(profile, fingerprint, target_model):
    if not profile or profile.get("profile_version") != PROFILE_VERSION or profile.get("approval_status") != "approved" or profile.get("schema_fingerprint") != fingerprint or profile.get("target_model") != target_model:
        return None
    allowed = TARGETS[target_model][2]
    mappings, sources, targets = [], set(), set()
    for mapping in profile.get("field_mappings", []):
        source, target = normalise_label(mapping.get("source_key")), str(mapping.get("target_field") or "")
        if not source or target not in allowed or source in sources or target in targets:
            return None
        sources.add(source); targets.add(target)
        mappings.append({"source_header": _display(mapping.get("source_header") or source), "source_key": source, "target_field": target, "confidence": 1.0, "match_type": "approved_profile"})
    return {"mappings": mappings, "unmapped_headers": [], "conflicts": []}


def analyse_import_schema(headers, *, sheet_name="", source_name="", observed_tokens=(), approved_profile=None):
    fingerprint = schema_fingerprint(headers, sheet_name=sheet_name)
    scope = classify_scope(headers, sheet_name=sheet_name, source_name=source_name, observed_tokens=observed_tokens)
    tokens = _tokens(headers, sheet_name, source_name, observed_tokens)
    target = classify_target_model(scope["scope"], tokens)
    mapping = propose_field_mappings(headers, target["target_model"])
    approved = _approved_mappings(approved_profile, fingerprint, target["target_model"]) if target["target_model"] else None
    if approved is not None:
        source_keys = {item["source_key"] for item in approved["mappings"]}
        approved["unmapped_headers"] = [_display(header) for header in headers if normalise_label(header) not in source_keys]
        mapping = approved
    fields = {item["target_field"] for item in mapping["mappings"]}
    missing = sorted({"first_name", "last_name"} - fields) if target["target_model"] not in {"", "facility", "traininginstitution"} else []
    ready = bool(target["target_model"] and scope["scope"] != "unclassified" and not mapping["conflicts"] and not missing)
    return {"schema_version": SCHEMA_VERSION, "preview_only": True, "database_writes": False, "automatic_promotion": False, "source_schema": {"sheet_name": _display(sheet_name), "header_count": len(headers), "schema_fingerprint": fingerprint}, "scope": scope, "target": target, "field_mapping": mapping, "missing_core_fields": missing, "approved_profile_used": approved is not None, "requires_human_review": True, "review_state": "ready_for_authorised_mapping_review" if ready else "manual_classification_or_mapping_review_required", "safety_notes": ["This analysis did not read or write registry records.", "No mapping may promote, merge, approve, or overwrite a legal record automatically.", "Only a reviewed, exact schema profile may be reused in a future controlled import."]}


def build_preview_report(headers, rows, *, sheet_name="", source_name="", header_row=1, structural_tokens=(), approved_profile=None):
    rows = list(rows)
    tokens = classification_tokens_from_rows(rows) | recognised_structural_tokens(structural_tokens)
    report = analyse_import_schema(headers, sheet_name=sheet_name, source_name=source_name, observed_tokens=tokens, approved_profile=approved_profile)
    def value_for(row, source_key):
        return next((value for key, value in row.items() if normalise_label(key) == source_key), "")
    report["sample_summary"] = {"rows_inspected": len(rows), "recognised_classification_tokens": sorted(tokens), "mapped_column_nonempty_counts": {item["source_key"]: sum(bool(str(value_for(row, item["source_key"]) or "").strip()) for row in rows) for item in report["field_mapping"]["mappings"]}, "raw_values_included": False}
    report["source_schema"]["header_row"] = header_row if header_row > 0 else None
    return report


def proposed_mapping_profile(analysis):
    target = str((analysis.get("target") or {}).get("target_model") or "")
    scope = str((analysis.get("scope") or {}).get("scope") or "")
    mappings = (analysis.get("field_mapping") or {}).get("mappings") or []
    if not target or scope not in {"nursing", "medical"} or not mappings:
        raise ValueError("A proposed profile requires an unambiguous scope, target model and explicit field mapping.")
    return {"profile_version": PROFILE_VERSION, "approval_status": "proposed", "schema_fingerprint": str((analysis.get("source_schema") or {}).get("schema_fingerprint") or ""), "scope": scope, "target_model": target, "field_mappings": [{"source_header": _display(item.get("source_header")), "source_key": normalise_label(item.get("source_key")), "target_field": str(item.get("target_field") or "")} for item in mappings], "safety": {"stores_raw_rows": False, "stores_personal_values": False, "requires_authorised_review": True, "allows_automatic_promotion": False, "profile_reuse_requires_exact_schema_fingerprint": True}}


def approved_profile_from_review(proposed_profile, *, approval_reference):
    reference = _display(approval_reference)
    if not reference or proposed_profile.get("profile_version") != PROFILE_VERSION or proposed_profile.get("approval_status") != "proposed":
        raise ValueError("Only a current proposed mapping profile with an approval reference can be approved.")
    profile = dict(proposed_profile)
    profile.update({"approval_status": "approved", "approval_reference": reference})
    return profile
