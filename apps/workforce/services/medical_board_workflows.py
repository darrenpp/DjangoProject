"""Controlled configuration for Medical Board application pathways.

The public form views intentionally remain the source of truth for the form
fields while this module provides the governed configuration needed by staff,
mobile intake, reporting, and pre-release checks.  It deliberately does not
invent statutory fees or document rules: those must be approved and entered by
an authorised Medical Board finance/policy owner before production launch.
"""

from datetime import date

from apps.workforce.models import ApplicationPathway, DynamicFormDefinition, RegulatoryBody


MEDICAL_BOARD_CODE = "PNG_MEDICAL_BOARD"

# These codes match Application.FORM_CHOICES and the enabled Medical Board
# mobile schemas.  CHWP and CHWF are controlled mobile/import pathways; they
# are not published in the current web-form menu until the matching web forms
# are formally approved.
PATHWAY_DEFINITIONS = (
    {
        "pathway_code": "MB_MEDICAL_INITIAL",
        "pathway_name": "Medical Practitioner Initial Registration",
        "applicant_type": "medical_practitioner",
        "primary_form_code": "MD1",
        "requires_payment": False,
        "creates_licence_type": "medical_registration",
        "sort_order": 10,
    },
    {
        "pathway_code": "MB_MEDICAL_RENEWAL",
        "pathway_name": "Medical Practitioner Renewal",
        "applicant_type": "medical_practitioner",
        "primary_form_code": "MD2",
        "requires_payment": True,
        "fee_rule_code": "MB_MEDICAL_RENEWAL",
        "creates_licence_type": "practising_certificate_renewal",
        "sort_order": 20,
    },
    {
        "pathway_code": "MB_HEO_INITIAL",
        "pathway_name": "Health Extension Officer Registration",
        "applicant_type": "health_extension_officer",
        "primary_form_code": "HEO1",
        "requires_payment": True,
        "fee_rule_code": "MB_HEO_REGISTRATION",
        "creates_licence_type": "heo_registration",
        "sort_order": 25,
    },
    {
        "pathway_code": "MB_CHW_INITIAL",
        "pathway_name": "Community Health Worker Registration",
        "applicant_type": "community_health_worker",
        "primary_form_code": "CHW1",
        "requires_payment": True,
        "fee_rule_code": "MB_CHW_REGISTRATION",
        "creates_licence_type": "chw_registration",
        "sort_order": 30,
    },
    {
        "pathway_code": "MB_CHW_PROVISIONAL",
        "pathway_name": "Community Health Worker Provisional Licence",
        "applicant_type": "community_health_worker",
        "primary_form_code": "CHWP",
        "requires_payment": True,
        "fee_rule_code": "MB_CHW_PROVISIONAL",
        "creates_licence_type": "chw_provisional_licence",
        "public_visible": False,
        "sort_order": 40,
    },
    {
        "pathway_code": "MB_CHW_FULL",
        "pathway_name": "Community Health Worker Full Licence",
        "applicant_type": "community_health_worker",
        "primary_form_code": "CHWF",
        "requires_payment": True,
        "fee_rule_code": "MB_CHW_FULL",
        "creates_licence_type": "chw_full_licence",
        "public_visible": False,
        "sort_order": 50,
    },
    {
        "pathway_code": "MB_SPECIALIST",
        "pathway_name": "Medical Specialist Registration",
        "applicant_type": "medical_specialist",
        "primary_form_code": "MBSP",
        "requires_payment": False,
        "creates_licence_type": "specialist_registration",
        "sort_order": 60,
    },
    {
        "pathway_code": "MB_RENEWAL",
        "pathway_name": "Medical Board Renewal Registration",
        "applicant_type": "medical_practitioner",
        "primary_form_code": "MBRN",
        "requires_payment": True,
        "fee_rule_code": "MB_RENEWAL_REGISTRATION",
        "creates_licence_type": "practising_certificate_renewal",
        "sort_order": 70,
    },
    {
        "pathway_code": "MB_FACILITY_ACCREDITATION",
        "pathway_name": "Medical Facility Accreditation",
        "applicant_type": "facility",
        "primary_form_code": "MBAC",
        "requires_payment": False,
        "creates_licence_type": "facility_accreditation",
        "sort_order": 80,
    },
    {
        "pathway_code": "MB_PRIVATE_FACILITY",
        "pathway_name": "Private Health Facility Checklist",
        "applicant_type": "facility",
        "primary_form_code": "MBPF",
        "requires_payment": True,
        "fee_rule_code": "MB_PRIVATE_FACILITY",
        "creates_licence_type": "private_facility_approval",
        "sort_order": 90,
    },
    {
        "pathway_code": "MB_TRAINING_FACILITY",
        "pathway_name": "Medical Training College Facility Review",
        "applicant_type": "training_facility",
        "primary_form_code": "MBTC",
        "requires_payment": False,
        "creates_licence_type": "training_facility_approval",
        "sort_order": 100,
    },
)

FORM_DEFINITIONS = (
    ("MD1", "Medical Board Initial Medical Practitioner Registration", "MB_MEDICAL_INITIAL"),
    ("MD2", "Medical Board Medical Practitioner Renewal", "MB_MEDICAL_RENEWAL"),
    ("HEO1", "Medical Board Health Extension Officer Registration", "MB_HEO_INITIAL"),
    ("CHW1", "Medical Board Community Health Worker Registration", "MB_CHW_INITIAL"),
    ("CHWP", "Medical Board Community Health Worker Provisional Licence", "MB_CHW_PROVISIONAL"),
    ("CHWF", "Medical Board Community Health Worker Full Licence", "MB_CHW_FULL"),
    ("MBSP", "Medical Board Specialist Registration", "MB_SPECIALIST"),
    ("MBRN", "Medical Board Renewal Registration", "MB_RENEWAL"),
    ("MBAC", "Medical Board Facility Accreditation Checklist", "MB_FACILITY_ACCREDITATION"),
    ("MBPF", "Medical Board Private Health Facility Checklist", "MB_PRIVATE_FACILITY"),
    ("MBTC", "Medical Board Training College Facility Form", "MB_TRAINING_FACILITY"),
)


def ensure_medical_board_configuration():
    """Create or update the governed Medical Board configuration safely.

    Fee schedules and statutory document requirements are intentionally not
    generated.  The system must never manufacture official prices or pretend
    that a generic upload field is an approved legal checklist.
    """
    body, _ = RegulatoryBody.objects.update_or_create(
        code=MEDICAL_BOARD_CODE,
        defaults={
            "name": "PNG Medical Board",
            "description": (
                "Controlled Medical Board configuration for practitioner, Community Health Worker, "
                "specialist, renewal, facility, and training-facility workflows."
            ),
            "is_active": True,
        },
    )

    pathway_map = {}
    for definition in PATHWAY_DEFINITIONS:
        configuration = {
            "payment_control": "Official fee schedule and receipt evidence must be approved before production use.",
            "approval_boundary": "No licence, practitioner record, payment, or notification changes without authorised staff approval and audit evidence.",
        }
        defaults = {
            "pathway_name": definition["pathway_name"],
            "applicant_type": definition["applicant_type"],
            "primary_form_code": definition["primary_form_code"],
            "fee_rule_code": definition.get("fee_rule_code", ""),
            "requires_payment": definition.get("requires_payment", False),
            "requires_registrar_approval": True,
            "creates_licence_type": definition["creates_licence_type"],
            "public_visible": definition.get("public_visible", True),
            "active": True,
            "sort_order": definition["sort_order"],
            "configuration": configuration,
        }
        pathway, _ = ApplicationPathway.objects.update_or_create(
            regulatory_body=body,
            pathway_code=definition["pathway_code"],
            defaults=defaults,
        )
        pathway_map[definition["pathway_code"]] = pathway

    for form_code, form_name, pathway_code in FORM_DEFINITIONS:
        DynamicFormDefinition.objects.update_or_create(
            regulatory_body=body,
            form_code=form_code,
            version="2026.1",
            defaults={
                "form_name": form_name,
                "pathway": pathway_map[pathway_code],
                "sections": [
                    "Applicant or facility identity",
                    "Registration, qualification, or facility details",
                    "Payment evidence where officially required",
                    "Supporting documents and declaration",
                ],
                "fields": [],
                "validation_rules": [
                    "Use the approved web or mobile form schema for field-level validation.",
                    "Staff must verify source evidence before approving an official action.",
                ],
                "visibility_rules": [],
                "required_documents": [],
                "mapped_model_fields": {},
                "active": True,
                "active_from": date(2026, 1, 1),
            },
        )
    return {
        "regulatory_body": body,
        "pathways": len(pathway_map),
        "forms": len(FORM_DEFINITIONS),
        "fee_schedules": 0,
        "fee_note": "No fee amounts were seeded; Medical Board approval is required before payment collection goes live.",
    }
