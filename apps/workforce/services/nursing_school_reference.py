"""Reviewed institution identities from the nursing-school list supplied 13 Oct 2026.

The photo supplies higher-education recognition categories, not ownership for
the first sixteen schools, programme accreditation dates, or a gazette number.
Only explicit aliases are resolved; generic university/location names remain
unmatched. Original source names are retained by the reconciliation command.
"""
import re
import unicodedata

SOURCE_REFERENCE = "Nursing-school recognition list supplied 13 October 2026"
RECOGNISED_STATUS = "Recognised higher education (supplied list)"
PENDING_STATUS = "Private - not under Higher Education yet"


def _school(number, name, aliases=(), *, recognised=True, source_name=None):
    return {"number": number, "name": name, "source_name": source_name or name,
            "aliases": aliases, "recognised": recognised,
            "status": RECOGNISED_STATUS if recognised else PENDING_STATUS}


NURSING_SCHOOLS = (
    _school(1, "Balimo College", ("Balimo College of Nursing",)),
    _school(2, "Divine Word University - Rabaul Campus", (
        "St Mary's School of Nursing", "St Mary School of Nursing", "St Mary's School of Nursing (DWU/Vunapope)",
        "St Mary's School of Nursing DWU", "St Mary School of Nursing DWU", "St Mary School of Nursing Vunapope",
        "St Mary SON", "St Marys SON", "St Mary's SON", "ST. MARY", "St Mary", "St May", "St Marys", "St Mary's",
        "DWU-St Mary' SON", "DWU - St Mary's School of Nursing", "DWU, St Mary's SON",
        "DWU St Marys, SON, Rabaul Campus", "St Mary' SON \" DWU\" Rabaul Campus", "St Mary's DWU",
        "St Mary's DWU ' SON", "St Mary's Vunapope - DWU", "St Mary's Vunapope - SON",
        "St Mary's Vunapope SON - DWU", "St Mary DWU SoN, Rabaul Campus", "St Marys DWU, Rabaul Campus",
        "St Marys SON-Vunapope", "St Marys Vunapope", "St Mary's Vunapope", "St,Mary SON-Vunapope",
        "St.Marys Vunapore", "St May's DWU - SON", "DWU Rabaul Campus",
    )),
    _school(3, "Innovative University of Enga", (
        "Inovative University of Enga", "Enga College of Nursing", "Enga CON", "Enga SON", "Engan CON",
        "Innovative University of Enga, Sopas campus", "Innovative University of Enga - Sopas Campus",
    )),
    _school(4, "Pacific Adventist University", (
        "Pacific Adventist University School of Nursing", "Pacific Adventist University – School of Nursing",
        "Pacific Adventist University � School of Nursing", "Pacific Adventist", "PAU", "PAU School of Health Science",
        "Pacific Adentist University", "Pacific Adeventist University", "Pacific Adventis University", "Pacific Adventist College",
    )),
    _school(5, "Bougainville College of Nursing", (
        "Bouganiville College of Nursing", "Bouganinville College of Nursing", "Arawa School of Nursing",
        "Arawa Schiool od Nursing", "Arawa SON", "Arawa SON - AROB", "ASON - AROB", "ASON AROB",
        "Awawa SON", "Awawa SON - AROB", "Arawa Nursing College",
    ), source_name="Bouganiville College of Nursing"),
    _school(6, "Divine Word University - Wewak Campus", (
        "St Benedict's School of Nursing", "St Benedict School of Nursing", "St Benedict School of Nursing (DWU)",
        "St Benedict School of Nursing DWU", "St Benedict SON", "St Benedicts SoN", "St Benedict",
        "DWU - St Benedict School of Nursing", "DWU, St Benedict SON", "St Benedict \"DWU\" SON", "DWU Wewak Campus",
    )),
    _school(7, "Highlands Regional School of Nursing", (
        "Highlands Regional College of Nursing", "Highlands Regional CON", "Highlands Regional College",
        "Highlands Reginonal College", "Highlands Reginonal College of Nursing", "Highlands Reginal College of Nursing",
        "Highlands Regional", "Highland Regional", "Highlands College of Nursing", "Highland College of Nursing",
        "Highland Regional College of Nursing", "HRCON - Goroka",
    )),
    _school(8, "Kundiawa School of Nursing", ("Kundiawa College of Nursing", "Kundiawa Collegel of Nursing", "Kundiawa CON", "Kundiawa SON")),
    _school(9, "Lae School of Nursing", ("Lae SON", "Lea SON")),
    _school(10, "Lutheran School of Nursing", ("Lutheran SON", "LuSON", "Madang Lutheran School of Nursing", "Lutheran School of Nursing, Madang")),
    _school(11, "Mendi School of Nursing", ("Mendi SON",)),
    _school(12, "Nazarene School of Nursing", (
        "Nazarene College of Nursing", "Nazarene CON", "Nazerene CON", "Narazene CON", "Narazene SON",
        "Nazarene SON", "Nazarene", "Nazarene N/College", "Nazerne College of Nursing",
    )),
    _school(13, "Rumginae School of Nursing", ("Rumginae SON",)),
    _school(14, "Sacred Heart School of Nursing, Lemakot", (
        "Sacred Heart School of Nursing", "Sacred Heart", "Lemakot SON", "Lemakot Sacred Heart",
        "Lemakot Sacred Heart School of Nursing", "Lemakot Sacred Health SON", "Lemakot Scared Heart SON",
        "Sacared Heart School of Nursing - Lemakot", "Sacred Heart Lemakot (SON)", "Sacred Heart Lemakot School of Nursing",
        "Sacred Heart SON - Lemakot", "Scared Heart )Lemakot) SON", "Scared Heart SON", "Scared Heart SON - Lemakot", "Scared Heart",
    )),
    _school(15, "St. Barnabas School of Nursing", (
        "St Barnabas School of Nursing", "St Barnabas", "St Barnbas", "Barnabas SON", "St Banabas", "St Barbanas", "St Baranabas",
        "St Banabas SON", "St Barnbas SON", "St Baranabas SON", "St. Barnabas SoN", "St Barnabas Son Alotau",
        "St. Barnabas School of Nursing (Dogura)",
    )),
    _school(16, "West New Britain School of Nursing", ("WNB School of Nursing", "WNB School of Nurseing", "WNB SON")),
    _school(17, "Tuna Bay School of Nursing", ("Tuna Bay", "Tuna Bay School of Nresing"), recognised=False),
    _school(18, "APIASETS School of Nursing", (
        "APIASETS", "APIASETS SON", "APIASETTS School of Nursing - NCD", "ASIA PACIFIC INSTITUTE OF APPLIED SOCIAL",
        "Asia Pacific Institute of Applied Social Economic & Technical Studies",
        "Asia Pacific Institute of Applied Social Economic & Technical Studies School of Nursing",
        "Asia Pacific Institute of Applied Social, Economic & Technical Studies (APIASETS) School of Nursing",
    ), recognised=False),
    _school(19, "East Sepik School of Nursing", ("East Sepik SON", "East Sepik College of Nursing"), recognised=False),
    _school(20, "Lenners SoN / Computer Health Science", ("Lener's School of Nursing", "Lenners School of Nursing", "Lenners SON", "Lener's SON"), recognised=False),
)


def _key(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    return re.sub(r"[^a-z0-9]", "", text.casefold())


_LOOKUP = {_key(label): school for school in NURSING_SCHOOLS for label in (school["name"], school["source_name"], *school["aliases"])}


def match_nursing_school(value):
    key = _key(value)
    return _LOOKUP.get(key) or _LOOKUP.get(re.sub(r"(?:19|20)\d{2}$", "", key))
