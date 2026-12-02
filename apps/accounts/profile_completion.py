PROFILE_COMPLETION_FIELDS = [
    ("first_name", "First name"),
    ("last_name", "Last name"),
    ("email", "Primary email"),
    ("phone", "Phone"),
    ("profile_image", "Profile photo"),
    ("job_title", "Current position / job title"),
    ("workplace_name", "Employer / facility"),
    ("work_status", "Work status"),
    ("professional_bio", "Professional bio"),
    ("qualification_summary", "Qualifications"),
    ("specialty_area", "Specialty area"),
    ("practice_country", "Country of practice"),
]


def _has_profile_value(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return bool(value)


def build_profile_completion(user):
    missing_fields = []
    for field_name, label in PROFILE_COMPLETION_FIELDS:
        if not _has_profile_value(getattr(user, field_name, None)):
            missing_fields.append({"name": field_name, "label": label})

    total = len(PROFILE_COMPLETION_FIELDS)
    completed = total - len(missing_fields)
    missing_labels = [field["label"] for field in missing_fields]
    return {
        "completed": completed,
        "total": total,
        "percent": round((completed / total) * 100) if total else 0,
        "missing_fields": missing_fields,
        "missing_labels": missing_labels,
        "missing_count": len(missing_fields),
        "missing_summary": ", ".join(missing_labels),
        "is_complete": not missing_fields,
    }
