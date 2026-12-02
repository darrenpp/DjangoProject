"""Deterministic, office-scoped answers backed by the ATP report calculation."""
import re
from django.urls import reverse
from django.utils import timezone
from .atp_gender_report import build_atp_gender_payload


def is_atp_gender_question(question):
    text = str(question or "").lower()
    atp = re.search(r"\batp\b|authority to practi[sc]e", text)
    gender = re.search(r"\b(gender|sex|female|male|women|men)\b", text)
    return bool(atp and gender)


def atp_gender_answer(question, scope):
    if scope not in {"nursing", "all"}:
        return {"title": "Office Scope Boundary", "answer": "Nursing Council ATP gender statistics are available only in an authorised Nursing Council workspace.", "bullets": [], "links": [], "suggestions": [], "_skip_live_model": True}
    years = list(dict.fromkeys(int(value) for value in re.findall(r"(?<!\d)\d{4}(?!\d)", str(question))))
    if len(years) > 2:
        return {"title": "ATP Gender Distribution", "answer": "Please specify one inclusive start and end year, for example 2022 to 2026.", "bullets": [], "links": [("Open ATP Gender Distribution", reverse("atp_gender_report"))], "suggestions": ["What is the total ATP gender distribution between 2022 and 2026?"], "_skip_live_model": True}
    start = years[0] if years else 2022
    end = years[-1] if years else timezone.localdate().year
    try:
        payload = build_atp_gender_payload(start, end)
    except ValueError as exc:
        return {"title": "ATP Gender Distribution", "answer": str(exc), "bullets": [], "links": [("Choose report years", reverse("atp_gender_report"))], "suggestions": [], "_skip_live_model": True}
    url = reverse("atp_gender_report") + f"?start_year={start}&end_year={end}"
    summary = "; ".join(f'{row["label"]}: {row["count"]:,} ({row["percentage"]:.2f}%)' for row in payload["gender_rows"])
    return {
        "title": f"ATP Gender Distribution | {start}-{end}",
        "answer": f'The whole Nursing Council operational register contains {payload["total"]:,} ATP records for {start}-{end}, inclusive. {summary}.',
        "bullets": [
            *[f'{row["year"]}: Female {row["female"]:,}; Male {row["male"]:,}; Not stated {row["missing"]:,}; Needs review {row["invalid"]:,}; Total {row["total"]:,}.' for row in payload["year_rows"]],
            "Counts include all Nursing Council import batches and records awaiting quality clearance; Medical Board imports and non-ATP records are excluded.",
            "These are stored ATP records, not unique practitioners. Repeat renewals and overlapping imports may count the same person more than once.",
            "Gender spelling variants are combined for reporting; stored data is unchanged. Zero in a year means no stored records, not proof that no ATPs were issued.",
        ],
        "links": [("Open ATP Gender Distribution", url), ("Download PDF for these years", url + "&format=pdf")],
        "suggestions": ["What is the ATP gender distribution for 2026?", "What is the total ATP gender distribution between 2022 and 2024?"],
        "sources": [{"label": "Live Nursing Council ATP gender report", "detail": f'Whole operational ATP register; recorded years {start}-{end}; {payload["total"]:,} records across {len(payload["source_rows"])} import batches. Calculated {payload["generated_at"]:%d %B %Y %H:%M} PNG time.', "url": url}],
        "_skip_live_model": True,
    }
