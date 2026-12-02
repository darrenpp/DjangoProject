from apps.documents.models import RepositoryScopedModel


BODY_SCOPES = {"nursing", "medical"}

NURSING_FORM_TYPE_CHOICES = [
    ("NC1", "NC1 - Provisional Licence"),
    ("NC2", "NC2 - Full Registration and Licence"),
    ("NC3", "NC3 - Licence Renewal"),
    ("NC4", "NC4 - Provisional Licence Checklist"),
    ("NC5", "NC5 - Overseas Full Registration"),
    ("NC6", "NC6 - Statement of Competency"),
    ("NC7", "NC7 - Midwifery Competency"),
    ("NC8", "NC8 - Temporary Licence"),
    ("NC9", "NC9 - Temporary Licence Checklist"),
    ("NC10", "NC10 - Child Nursing Competency"),
    ("NC11", "NC11 - Double Major Full Registration"),
    ("NC_CHECKLIST", "Nursing Council Registration Checklist"),
]

MEDICAL_FORM_TYPE_CHOICES = [
    ("MD1", "Medical Board Initial Registration"),
    ("MD2", "Medical Board Renewal"),
    ("HEO1", "Health Extension Officer Registration"),
    ("CHW1", "Community Health Worker Registration"),
    ("MBSP", "Medical Board Specialist Application"),
    ("MBRN", "Medical Board Renewal Registration"),
    ("MBAC", "Medical Board Facility Accreditation Checklist"),
    ("MBPF", "Medical Board Private Facility Checklist"),
    ("MBTC", "Medical Board Training College Facility Form"),
    ("MEDICAL_BOARD", "Medical Board Form"),
]

BASE_FORM_TYPE_CHOICES = [
    ("UNKNOWN", "Unclassified"),
]
OTHER_FORM_TYPE_CHOICE = ("OTHER", "Other Form")

FORM_TYPES_BY_SCOPE = {
    "nursing": {value for value, _label in NURSING_FORM_TYPE_CHOICES},
    "medical": {value for value, _label in MEDICAL_FORM_TYPE_CHOICES},
}
GLOBAL_FORM_TYPE_CHOICES = (
    BASE_FORM_TYPE_CHOICES
    + NURSING_FORM_TYPE_CHOICES
    + MEDICAL_FORM_TYPE_CHOICES
    + [OTHER_FORM_TYPE_CHOICE]
)


def body_scopes_from_document_scopes(document_scopes):
    return [scope for scope in (document_scopes or []) if scope in BODY_SCOPES]


def primary_body_scope(document_scopes):
    body_scopes = body_scopes_from_document_scopes(document_scopes)
    return body_scopes[0] if len(body_scopes) == 1 else ""


def form_type_choices_for_body_scopes(body_scopes):
    scopes = body_scopes_from_document_scopes(body_scopes)
    if not scopes or set(scopes) == BODY_SCOPES:
        return GLOBAL_FORM_TYPE_CHOICES

    choices = list(BASE_FORM_TYPE_CHOICES)
    if "nursing" in scopes:
        choices.extend(NURSING_FORM_TYPE_CHOICES)
    if "medical" in scopes:
        choices.extend(MEDICAL_FORM_TYPE_CHOICES)
    choices.append(OTHER_FORM_TYPE_CHOICE)
    return choices


def regulatory_body_choices_for_document_scopes(document_scopes):
    if document_scopes is None:
        return [("unknown", "Unclassified"), ("nursing", "Nursing Council"), ("medical", "Medical Board")]
    scopes = body_scopes_from_document_scopes(document_scopes)
    choices = [("unknown", "Unclassified")]
    for value, label in RepositoryScopedModel.OFFICE_SCOPE_CHOICES:
        if value in scopes:
            choices.append((value, label))
    return choices


def allowed_regulatory_body_values(document_scopes):
    return {value for value, _label in regulatory_body_choices_for_document_scopes(document_scopes)}


def allowed_form_type_values(body_scopes):
    return {value for value, _label in form_type_choices_for_body_scopes(body_scopes)}


def form_type_allowed_for_scope(form_type, scope):
    value = str(form_type or "").upper()
    if value in {"", "UNKNOWN", "OTHER"}:
        return True
    if scope in FORM_TYPES_BY_SCOPE:
        return value in FORM_TYPES_BY_SCOPE[scope]
    return True


def trusted_ocr_scope_from_document_version(document_version):
    scope = getattr(getattr(document_version, "document", None), "office_scope", "")
    return scope if scope in BODY_SCOPES else ""


def coerce_classification_for_scope(form_type, regulatory_body, trusted_scope):
    if trusted_scope not in BODY_SCOPES:
        return form_type or "UNKNOWN", regulatory_body or "unknown"
    if form_type_allowed_for_scope(form_type, trusted_scope):
        return form_type or "UNKNOWN", trusted_scope
    return "UNKNOWN", trusted_scope
