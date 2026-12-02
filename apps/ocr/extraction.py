import re
from datetime import datetime


FORM_DEFINITIONS = [
    (
        "NC2",
        "nursing",
        (
            "form nc 2",
            "form nc2",
            "full registration",
            "application for full registration and licence to practise",
            "application for renewal of licence to practise",
        ),
    ),
    (
        "NC6",
        "nursing",
        (
            "nc 6 statement of competency",
            "nc6 statement of competency",
            "statement of competency for full licence",
            "domain 1 professional and ethical practice",
        ),
    ),
    ("NC1", "nursing", ("form nc 1", "form nc1", "application for provisional licence")),
    ("NC3", "nursing", ("form nc 3", "form nc3", "renewal of licence to practise")),
    ("NC4", "nursing", ("form nc 4", "form nc4", "checklist for provisional licence")),
    ("NC5", "nursing", ("form nc 5", "form nc5", "overseas full registration")),
    ("NC7", "nursing", ("form nc 7", "form nc7", "competency for full licence midwifery")),
    ("NC8", "nursing", ("form nc 8", "form nc8", "temporary licence to practise")),
    ("NC9", "nursing", ("form nc 9", "form nc9", "temporary licence criteria")),
    ("NC10", "nursing", ("form nc 10", "form nc10", "child nursing competency")),
    ("NC11", "nursing", ("form nc 11", "form nc11", "double major full registration")),
    (
        "NC_CHECKLIST",
        "nursing",
        (
            "checklist form registration",
            "checklist for full registration",
            "original treasury official receipt",
        ),
    ),
    (
        "MD1",
        "medical",
        (
            "form md 1",
            "form md1",
            "medical practitioner registration",
            "application for registration as a medical practitioner",
        ),
    ),
    ("MD2", "medical", ("medical practitioner renewal", "renewal certificate to practice")),
    ("HEO1", "medical", ("health extension officer registration", "heo registration")),
    ("CHW1", "medical", ("community health worker registration", "chw registration")),
    (
        "MEDICAL_BOARD",
        "medical",
        (
            "papua new guinea medical board",
            "medical registration act",
            "medical board form",
            "medical board application",
        ),
    ),
]


FIELD_LABELS = (
    "family name",
    "surname",
    "first name",
    "full name",
    "name of applicant",
    "date of birth",
    "nationality",
    "gender",
    "sex",
    "contact no",
    "phone",
    "email address",
    "registration no",
    "provisional registration no",
    "practitioner no",
    "licence no",
    "license no",
    "name of employer",
    "name of employment agency",
    "employment agency",
    "place of work",
    "occupation",
    "province",
    "postal address",
)


def _normalise_text(value):
    return " ".join(str(value or "").replace("\x00", " ").split()).strip(" :-|")


def _first_match(text, patterns):
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            value = _normalise_text(match.group(1))
            if value:
                return value
    return ""


def _label_value(text, labels, *, max_length=160):
    label_pattern = "|".join(re.escape(label) for label in labels)
    next_label_pattern = "|".join(re.escape(label) for label in FIELD_LABELS)
    pattern = (
        rf"(?:{label_pattern})\s*(?:no\.?|number|:|-)?\s*"
        rf"(.{{1,{max_length}}}?)(?=\s+(?:{next_label_pattern})\b|$)"
    )
    return _first_match(text, (pattern,))


def _normalise_date(value):
    value = _normalise_text(value)
    for date_format in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            continue
    return value


def _normalise_identifier(value):
    value = _normalise_text(value).upper()
    if not value or not any(character.isdigit() for character in value):
        return ""
    return value


def classify_form(text):
    normalised = _normalise_text(text).lower()
    best = ("UNKNOWN", "unknown", 0)
    for form_type, regulatory_body, markers in FORM_DEFINITIONS:
        score = sum(1 for marker in markers if marker in normalised)
        if score > best[2]:
            best = (form_type, regulatory_body, score)
    return best[0], best[1]


def extract_structured_fields(text):
    cleaned = _normalise_text(text)
    if not cleaned:
        return {}

    last_name = _label_value(cleaned, ("family name/surname", "family name", "surname"), max_length=80)
    first_name = _label_value(cleaned, ("first name",), max_length=80)
    full_name = _label_value(
        cleaned,
        ("full name of applicant", "name of applicant", "applicant name", "full name"),
        max_length=140,
    )
    if not full_name and (first_name or last_name):
        full_name = _normalise_text(f"{first_name} {last_name}")

    fields = {
        "applicant_name": full_name,
        "first_name": first_name,
        "last_name": last_name,
        "date_of_birth": _normalise_date(
            _first_match(
                cleaned,
                (
                    r"(?:date\s+of\s+birth|dob)\s*[:\-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{1,2}-\d{1,2})",
                ),
            ),
        ),
        "nationality": _label_value(cleaned, ("nationality",), max_length=70),
        "gender": _first_match(cleaned, (r"\b(?:gender|sex)\s*[:\-]?\s*(male|female)\b",)),
        "contact_number": _first_match(
            cleaned,
            (r"(?:contact\s*(?:no\.?|number)?|phone)\s*[:\-]?\s*(\+?\d[\d ()-]{5,20})",),
        ),
        "email_address": _first_match(
            cleaned,
            (r"\b([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})\b",),
        ),
        "registration_number": _normalise_identifier(_first_match(
            cleaned,
            (
                r"(?:provisional\s+)?reg(?:istration)?\s*(?:no\.?|number)\s*[:#-]?\s*([A-Z0-9/-]{3,})",
            ),
        )),
        "practitioner_number": _normalise_identifier(_first_match(
            cleaned,
            (r"practitioner\s*(?:no\.?|number)?\s*[:#-]?\s*([A-Z0-9/-]{3,})",),
        )),
        "licence_number": _normalise_identifier(_first_match(
            cleaned,
            (r"licen[cs]e\s*(?:no\.?|number)?\s*[:#-]?\s*([A-Z0-9/-]{3,})",),
        )),
        "employer_name": _label_value(
            cleaned,
            ("name of employment agency", "employment agency", "name of employer"),
            max_length=140,
        ),
        "place_of_work": _label_value(cleaned, ("place of work",), max_length=140),
        "occupation": _label_value(cleaned, ("occupation",), max_length=100),
        "province": _label_value(cleaned, ("province",), max_length=80),
        "postal_address": _label_value(cleaned, ("postal address", "address in full"), max_length=180),
    }
    return {key: value for key, value in fields.items() if value}


def analyse_ocr_text(text):
    form_type, regulatory_body = classify_form(text)
    return {
        "form_type": form_type,
        "regulatory_body": regulatory_body,
        "fields": extract_structured_fields(text),
    }
