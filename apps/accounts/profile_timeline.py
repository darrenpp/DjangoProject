"""Private work and education history for the account's explicitly linked record."""
from datetime import date
from urllib.parse import urlencode

from django.utils import timezone

from apps.workforce.models import EmploymentRecord, PostingHistory, Qualification


def duration_label(start, end):
    if not start or not end or end < start:
        return ""
    months = (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)
    years, months = divmod(max(0, months), 12)
    parts = []
    if years:
        parts.append(f"{years} year{'s' if years != 1 else ''}")
    if months:
        parts.append(f"{months} month{'s' if months != 1 else ''}")
    return ", ".join(parts) or "Less than a month"


def maps_link(name, location="", country=""):
    if not name:
        return ""
    query = ", ".join(str(part).strip() for part in (name, location, country) if part and str(part).strip())
    return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": query})


def build_profile_timeline(user, today=None):
    today = today or timezone.localdate()
    entries = []

    def add(kind, name, title, start=None, end=None, current=False, year=None, location="", country="", source="Recorded history"):
        current = current and not end and (not start or start <= today)
        period_start = start.strftime("%b %Y") if start else "Start date not recorded"
        period_end = end.strftime("%b %Y") if end else "Present" if current else str(year) if year else "End date not recorded"
        entries.append({
            "kind": kind, "name": name or ("Institution not recorded" if kind == "education" else "Facility not recorded"),
            "title": title or ("Qualification not recorded" if kind == "education" else "Job title not recorded"),
            "maps_url": maps_link(name, location, country), "location": location,
            "period": f"{period_start} – {period_end}", "current": current,
            "duration": duration_label(start, today if current else end), "source": source,
            "sort_date": start or end or (date(year, 1, 1) if year and 1 <= year <= 9999 else date.min),
        })

    if user.professional_record_status == "linked" and user.professional_record is not None:
        relation = {"content_type_id": user.professional_content_type_id, "object_id": user.professional_object_id}
        seen = set()
        for employment in EmploymentRecord.objects.filter(**relation).exclude(review_status__in=["staged", "rejected"]).select_related("facility"):
            name = employment.facility.name if employment.facility else employment.facility_name_raw or employment.employer_name or employment.place_of_work
            title = employment.position_title or employment.position_held or employment.occupation
            seen.add((name.casefold().strip(), title.casefold().strip(), employment.start_date, employment.end_date))
            add("work", name, title, employment.start_date, employment.end_date, employment.is_current,
                location=", ".join(filter(None, [employment.district, employment.province])))
        for posting in PostingHistory.objects.filter(**relation).select_related("facility", "facility__location"):
            name = posting.facility.name if posting.facility else ""
            key = (name.casefold().strip(), posting.position_title.casefold().strip(), posting.start_date, posting.end_date)
            if key in seen:
                continue
            seen.add(key)
            add("work", name, posting.position_title, posting.start_date, posting.end_date, posting.is_current,
                location=str(posting.facility.location) if posting.facility and posting.facility.location else "")
        for qualification in Qualification.objects.filter(**relation).select_related("institution"):
            institution = qualification.institution
            add("education", institution.name if institution else qualification.institution_name,
                qualification.qualification_name or qualification.program_completed,
                qualification.date_started, qualification.date_completed, year=qualification.completion_year,
                location=institution.location_name if institution else "",
                country=qualification.country or (institution.country if institution else ""))

    # A personal workplace supplies a useful entry even before an official record is linked.
    workplace = (user.workplace_name or "").strip()
    if workplace and not any(item["kind"] == "work" and item["name"].casefold() == workplace.casefold() for item in entries):
        add("work", workplace, user.job_title, current=True, country=user.practice_country, source="From your profile · dates not provided")
    entries.sort(key=lambda entry: (entry["current"], entry["sort_date"]), reverse=True)
    return entries
