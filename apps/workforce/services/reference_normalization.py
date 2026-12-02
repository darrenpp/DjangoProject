"""Conservative, reusable cleanup rules for reference labels.

The platform receives historical workbook data whose label columns are not
foreign keys.  These helpers deliberately correct only established aliases,
formatting variants and clear spelling mistakes.  They do *not* guess at
similarly named facilities or institutions.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable


def clean_reference_text(value: object) -> str:
    """Return a stable human-readable value without changing its meaning."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = text.replace("’", "'").replace("`", "'")
    return " ".join(text.replace("\n", " ").split())


def reference_key(value: object) -> str:
    """Case/punctuation-insensitive key used only for known alias matching."""
    text = unicodedata.normalize("NFKD", clean_reference_text(value))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def _build_alias_map(rules: Iterable[tuple[str, Iterable[str]]]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for canonical, values in rules:
        for value in (canonical, *values):
            key = reference_key(value)
            if key:
                aliases[key] = canonical
    return aliases


# These are literal spelling/formatting variants of labels that are already
# present in the registry.  Do not add taxonomy changes (for example payment
# categories or qualification titles) here.
CADRE_RULES = (
    ("Community Health Worker", ("Community Health Worker (CHW)",)),
    ("General Nurse", ("Genearal Nurse", "Geneal Nurse", "Gerneral Nurse", "Genaral Nurse")),
    ("Nurse Aide", ("Nurse Aid", "nurse Aide")),
    ("Enrolled Nurse", ("Enroled Nurse",)),
    ("Specialist Nurse", ("Spacialist Nurse", "Specialist Nuse", "Specialsit Nurse", "Specialst Nurse")),
    (
        "Specialist Midwife",
        (
            "Specialsit Midwife", "Specialis Midwife", "Specilaist Midwife", "Specialisst Midwife",
            "Speciaist Midwife", "Speciialist Midwife", "Speicalist Midwife", "Specilist Midwife",
            "Specialst Midwife", "Sppecialist Midwife",
        ),
    ),
    (
        "Specialist Acute Care Nurse",
        ("Specialsit Acute Care Nurse", "Speciaist Acute Care Nurse", "Specialst Acute Care Nurse"),
    ),
    ("Specialist Eye Care Nurse", ("Specialsit Eye Care Nurse", "Specialisst Eye Care Nurse")),
    (
        "Specialist Paediatric Nurse",
        (
            "Specialist Pediatric Nurse", "Specialsit Pediatric Nurse", "Specialsit Paediatric Nurse",
            "Specialsi Pediatric Nurse", "Specilaist Pediatric Nurse", "Specialist Pediatrict Nurse",
            "Specialist P+G3664ediatric Nurse",
        ),
    ),
    (
        "Specialist Maternal and Child Health Nurse",
        (
            "Specialist Maternal Child Health Nurse", "Specialist Maternal & Child Health Nurse",
            "Specialist Maternal and Child Health Nurse", "Specialis Maternal Child Health Nurse",
            "Specialist Maternal Child & Health Nurse", "Specialsit Maternal Child Health Nurse",
            "Specialsit Maternal and Child Health Nurse",
        ),
    ),
)
CADRE_ALIASES = _build_alias_map(CADRE_RULES)


# The existing Nursing Council reference breakdown defines these as its
# canonical school labels.  Ambiguous short aliases (notably ``Kundiawa``)
# are intentionally left out of the shared aliases below.
NURSING_INSTITUTION_RULES = (
    ("APIASETS School of Nursing", ("APIASETS", "ASIA PACIFIC INSTITUTE OF APPLIED SOCIAL")),
    ("Atoifi Adventist College of Nursing", ("ATOIFI ADVENTIST", "ATOIFI", "Atoifi Adventist Con")),
    ("Bougainville College of Nursing", ("BOUGAINVILLE COLLEGE OF NURSING", "BOUGANINVILLE COLLEGE OF NURSING", "ASON AROB", "AWAWA SON")),
    ("Divine Word University School of Nursing", ("DIVINE WORD UNIVERSITY", "DWU SON", "DWU SCHOOL OF NURSING")),
    ("East Sepik School of Nursing", ("EAST SEPIK SCHOOL OF NURSING", "EAST SEPIK SON", "EAST SEPIK COLLEGE OF NURSING")),
    ("Enga College of Nursing", ("ENGA COLLEGE OF NURSING", "ENGA CON", "ENGA SON", "ENGAN CON")),
    ("Goroka School of Nursing", ("GOROKA SCHOOL OF NURSING", "GOROKA SON")),
    (
        "Highlands Regional College of Nursing",
        (
            "HIGHLANDS REGIONAL COLLEGE OF NURSING", "HIGHLANDS REGIONAL CON", "HIGHLANDS REGIONAL COLLEGE",
            "HIGHLANDS REGINONAL COLLEGE", "HIGHLANDS REGIONAL", "HIGHLAND REGIONAL",
            "HIGHLANDS COLLEGE OF NURSING", "HIGHLAND COLLEGE OF NURSING",
        ),
    ),
    ("Kundiawa College of Nursing", ("KUNDIAWA COLLEGE OF NURSING",)),
    ("Lae School of Nursing", ("LAE SCHOOL OF NURSING", "LAE SON", "LEA SON")),
    ("Lutheran School of Nursing", ("LUTHERAN SCHOOL OF NURSING", "LUTHERAN SON", "LUSON")),
    ("Madang School of Nursing", ("MADANG SCHOOL OF NURSING", "MADANG SON")),
    ("Mendi School of Nursing", ("MENDI SCHOOL OF NURSING", "MENDI SON")),
    ("Nazarene College of Nursing", ("NAZARENE COLLEGE OF NURSING", "NAZARENE CON", "NAZERENE CON", "NARAZENE CON")),
    ("Pacific Adventist University School of Nursing", ("PACIFIC ADVENTIST", "PAU")),
    ("Sacred Heart School of Nursing, Lemakot", ("SACRED HEART", "LEMAKOT SON", "LEMAKOT SACRED HEART", "SCARED HEART")),
    ("St Barnabas School of Nursing", ("ST BARNABAS", "ST BARNBAS", "BARNABAS SON", "ST BANABAS", "ST BARBANAS", "ST BARANABAS")),
    ("St Benedict's School of Nursing", ("ST BENEDICT",)),
    ("St Mary's School of Nursing", ("ST MARY", "ST MAY", "ST. MARY", "ST MARYS", "ST MARY'S")),
    ("West New Britain School of Nursing", ("WEST NEW BRITAIN SCHOOL OF NURSING", "WNB SCHOOL OF NURSING", "WNB SON")),
)
NURSING_INSTITUTION_ALIASES = _build_alias_map(NURSING_INSTITUTION_RULES)


# Canonical names are transcribed from the Medical Board CHW training-school
# reference list.  Only non-ambiguous aliases are kept here.
MEDICAL_CHW_INSTITUTION_RULES = (
    ("Braun CHW Training School", ("Braun", "Braun CHWTS", "Braun Training School", "Braun APO Training School")),
    ("Gaubin CHW Training School", ("Gaubin", "Gaubin CHWTS")),
    ("Telefomin CHW Training College", ("Telefomin", "Telefomin CHWTC", "Telefomin CHW T College")),
    ("Onamuga CHW Training College", ("Onamuga", "Onamuga CHWTC", "Onamunga")),
    ("Kumin Training College", ("Kumin", "Kumin CHWTS")),
    ("Kugumanda CHW Training College", ("Kugumanda CHWTS", "Kugumanda Foursquare CHWTS", "Kugumanda Forsquare CHWTS")),
    ("Rumginae CHW Training College", ("Rumginae", "Rumginae CHWTS", "Rumbinae", "Runginae")),
    ("Tinsley CHW Training College", ("Tinsley", "Tinsey", "Tingsley", "Tnsley", "Tinsley CHWTS")),
    ("Kapuna CHW Training College", ("Kapuna", "Kapuna CHWTS")),
    (
        "St. Gerard CHW Training College",
        ("St Gerard", "St. Gerard", "St Gerard's", "St. Gerard's", "Gerard's", "Gerards", "St Geards", "St Gerard's CHWTS", "St. Gerard's CHWTS"),
    ),
    (
        "St Margaret CHW Training College",
        ("St Margaret", "St. Margaret", "St Margarets", "St. Margarets", "St Margaret's CHWTS", "St. Margaret's CHWTS", "Sr. Margaret"),
    ),
    ("Salamo CHW Training College", ("Salamo", "Salamo CHWTC")),
    ("Rabaul CHW Training College", ("Rabaul", "Rabaul CHWTC", "Rabaul CHW T College")),
    ("Lemakot CHW Training College", ("Lemakot", "Lemakot CHWTC")),
    ("Tamanalo CHW Training College", ("Tamanalo", "Tamanalo CHWTC")),
    ("Kwikila CHW College", ("Kwikila", "Kwikila CHW College")),
    ("Tombil CHW College", ("Tombil", "Tombil CHWTS", "Tombil Adventist CHWTS")),
    ("Okari AOG CHW Training College", ("Okari AOG", "Okari AOG CHWTC")),
    ("Bulu CHW Training College", ("Bulu", "Bulu CHWTC", "Bulu CHWT College")),
    ("PAI CHW Training College", ("PAI", "PAI CHW College")),
    ("Career CHW Training College", ("Career Training Inst.", "Career CHW Training College")),
    ("APIASETS CHW Training College", ("APIASETS CHWTS", "APIASETS National Capital District")),
    ("Raihu CHW Training College", ("Raihu CHWTS", "Raihu CHTS")),
)
MEDICAL_CHW_INSTITUTION_ALIASES = _build_alias_map(MEDICAL_CHW_INSTITUTION_RULES)


INSTITUTION_SPELLING_ALIASES = _build_alias_map((
    ("Bataan Peninsula State University, City of Balanga", ("Bataaan Pennsula State University,City Of Balanga",)),
    ("Mt. Ambra", ("Mt Ambra", "Mt, Ambra", "Mt. Amba")),
    ("Immanuel", ("Immanel",)),
))


FACILITY_RULES = (
    ("Port Moresby General Hospital", ("Portmoresby General Hospital", "Port Moresby General Hospitall", "Port Moresby General Hospita", "POM General Hospital")),
    ("Catholic Health Services", ("Catholic Healt H Services",)),
    ("Enga Provincial Health Authority", ("- Enga Provincial Health Authority", "Enga Provincial Healther Authority")),
    ("Milne Bay Provincial Health Authority", ("- Milne Bay Provincial Health Authority", "Milne Bay Provincial Heallth Authority")),
    ("East Sepik Provincial Health Authority", ("- East Sepik Provincial Health Authority", "East Sepik Provincial Health Authroity", "East Sepik Provinical Health Authority")),
    ("West New Britain Provincial Health Authority", ("- West New Britain Provincial Health Authority", "West New Britian Provincial Health Authority")),
    ("East New Britain Provincial Health Authority", ("-East New Britain Provincial Health Authority", "East New Britain Proviincial Health Authority", "East New Britain Povincial Health Authority", "East New Britian Provincial Health Authority")),
    ("Eastern Highlands Provincial Health Authority", ("- Eastern Highlands Provincial Health Authority",)),
    ("Western Provincial Health Authority", ("- Western Provincial Health Authority", "Western Provincial Health Authroity")),
    ("New Ireland Provincial Health Authority", ("- New Ireland Provincial Health Authority", "New New Ireland Provincial Health Authority")),
    ("Gulf Provincial Health Authority", ("- Gulf Provincial Health Authority", "Gulf Provincial Health Authoirty")),
    ("Morobe Provincial Health Authority", ("- Morobe Provincial Health Authority", "Morobe Proivncial Health Authority", "Morobe Provincial Health Authroty")),
    ("Southern Highlands Provincial Health Authority", ("Southern Highlands Provincial Health Authorithy",)),
    ("Western Highlands Provincial Health Authority", ("Western Higlands Provincial Health Authority", "Western Highlans Provincial Health Authority")),
    ("NCD Provincial Health Authority", ("NCD Provincial Health Authorit", "NCD Provincial Healht Authority")),
    ("Hela Provincial Health Authority", ("Hela Provincial Health Authroity",)),
    ("Madang Provincial Health Authority", ("Madang Provinical Health Authority",)),
    ("Northern Provincial Health Authority", ("Northern Provincil Health Authority",)),
    ("Simbu Provincial Health Authority", ("Simbu Provincial Helalth Authority",)),
    ("Kundiawa General Hospital", ("Kundiawa General Hospital.", "Kundiawa General Haospital")),
    ("Marie Stopes PNG", ("Marie Stopes - PNG", "Marie Stops PNG", "Mariestops PNG", "Maries Stops PNG")),
    ("East New Britain Provincial Health Authority - Rabaul Hospital", ("East New Britain Provincial Health Authority - Rabual Hospital",)),
    ("Porgera District Hospital", ("Pogera District Hospital", "Porgera Disrtict Hospital")),
    ("Porgera Hospital", ("Pogera Hospital", "Porgera Hosptial")),
    ("Porgera Joint Venture", ("Pogera Joint Venture",)),
    ("Kundiawa Hospital", ("Kundiwa Hospital",)),
    ("Goroka Provincial Hospital", ("Goroka Provincial Hopspital",)),
    ("Laloki Psychiatric Hospital", ("Laoki Psychiatric Hospital", "Laloki Phychiatric Hospital")),
    ("Wewak General Hospital", ("Weweak General Hospital",)),
    ("Mendi General Hospital", ("Mendi Genrel Hospital",)),
    ("Lorengau Hospital", ("Lorengau Hospistal",)),
    ("Kainantu Rural Hospital", ("Kainatu Rural Hospital",)),
    ("Diwai Pharmaceuticals Ltd", ("Diwai Pharmaceticals Ltd", "Diwai Pharmeceticals Ltd", "Diwa Pharmaceuticals Ltd")),
    ("Archdiocese of Port Moresby Health Services", ("Achdiocese Of Port Moresby Health Services", "Archidocese Of Port Moresby Health Services")),
    ("Evangelical Church of PNG", ("Evagelical Church Of PNG",)),
    ("Wesleyan Church Health Services", ("Weslyan Church Health Services",)),
    ("Pioneer Bible Translators", ("Pineer Bible Translators",)),
    ("Chemcare Group Ltd", ("Chermcare Group Ltd",)),
    ("Nazarene College of Nursing", ("Nazarenew College Of Nursing", "Nazarene Coll Of Nursing")),
    ("Lutheran School of Nursing", ("Lutheran School Of Nnursing", "Lutheren School Of Nursing")),
    ("St John Ambulance", ("St John Ambuance",)),
    ("Ramu Agri Industries", ("Ramu Agri-Industries",)),
    ("St Mary's Hospital Vunapope", ("St.Mary'S Hospital Vunapope", "St Marys Vunapope Hospital")),
)
FACILITY_ALIASES = _build_alias_map(FACILITY_RULES)


def canonical_cadre_label(value: object) -> str:
    text = clean_reference_text(value)
    return CADRE_ALIASES.get(reference_key(text), text)


def canonical_institution_label(value: object, *, scope: str = "") -> str:
    """Resolve only established institution aliases for the given office scope."""
    text = clean_reference_text(value)
    key = reference_key(text)
    if not key:
        return text
    overseas_match = re.fullmatch(r"overseas\s*[_-]\s*(.+)", text, flags=re.IGNORECASE)
    if overseas_match:
        return f"Overseas - {clean_reference_text(overseas_match.group(1))}"
    if scope == "nursing":
        from .nursing_school_reference import match_nursing_school
        school = match_nursing_school(text)
        if school:
            return school["name"]
        return NURSING_INSTITUTION_ALIASES.get(key, INSTITUTION_SPELLING_ALIASES.get(key, text))
    if scope == "medical":
        return MEDICAL_CHW_INSTITUTION_ALIASES.get(key, INSTITUTION_SPELLING_ALIASES.get(key, text))

    nursing = NURSING_INSTITUTION_ALIASES.get(key)
    medical = MEDICAL_CHW_INSTITUTION_ALIASES.get(key)
    if nursing and not medical:
        return nursing
    if medical and not nursing:
        return medical
    if nursing == medical:
        return nursing or INSTITUTION_SPELLING_ALIASES.get(key, text)
    return INSTITUTION_SPELLING_ALIASES.get(key, text)


def canonical_facility_label(value: object) -> str:
    text = clean_reference_text(value)
    return FACILITY_ALIASES.get(reference_key(text), text)


def infer_reference_scope(*, target_model: str = "", source_kind: str = "") -> str:
    """Infer the safest office scope without reclassifying an unknown record."""
    if source_kind == "medical_board_workbook" or target_model in {"medicaldoctor", "communityhealthworker"}:
        return "medical"
    if target_model in {"nursingprofessional", "midwife", "nurseaide", "healthstudent"}:
        return "nursing"
    return ""
