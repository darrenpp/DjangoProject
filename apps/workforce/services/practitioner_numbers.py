import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.dashboard.models import NursingLifecycleFact, RegistryArchiveRecord
from apps.workforce.models import (
    CommunityHealthWorker,
    HealthStudent,
    MedicalDoctor,
    Midwife,
    NurseAide,
    NursingProfessional,
    PracticingLicenseRecord,
    PractitionerNumberAssignment,
    PractitionerNumberAssignmentBatch,
    PractitionerNumberSequence,
)


NURSING_SCOPE = "nursing"
MEDICAL_SCOPE = "medical"
SCOPE_CHOICES = {NURSING_SCOPE, MEDICAL_SCOPE}
SCOPE_PREFIXES = {
    NURSING_SCOPE: "NC-PN",
    MEDICAL_SCOPE: "MB-PN",
}
SCOPE_PROFESSIONAL_MODELS = {
    NURSING_SCOPE: (NursingProfessional, Midwife, NurseAide, HealthStudent),
    MEDICAL_SCOPE: (MedicalDoctor, CommunityHealthWorker),
}
SCOPE_IMPORT_TARGETS = {
    NURSING_SCOPE: ("nursingprofessional", "midwife", "nurseaide", "healthstudent"),
    MEDICAL_SCOPE: ("medicaldoctor", "communityhealthworker", "other"),
}
GENERATED_PRACTITIONER_PATTERN = re.compile(r"^(NC|MB)-PN-(\d{4})-(\d{6,})$", re.IGNORECASE)
PLACEHOLDER_IDENTIFIER_VALUES = {
    "na",
    "n/a",
    "nil",
    "none",
    "notapplicable",
    "notavailable",
    "notprovided",
    "pending",
    "tba",
    "unknown",
}


class PractitionerNumberConfigurationError(ValueError):
    pass


@dataclass
class PractitionerNumberCandidate:
    scope: str
    obj: object
    field_name: str
    identity_key: str
    batch_year: int
    full_name: str
    registration_no: str
    source_model: str
    source_reference: str
    existing_number: str = ""


def format_practitioner_number(scope, year, number):
    prefix = SCOPE_PREFIXES[scope]
    return f"{prefix}-{int(year):04d}-{int(number):06d}"


def is_generated_practitioner_number(value):
    return bool(GENERATED_PRACTITIONER_PATTERN.match(str(value or "").strip()))


def is_placeholder_practitioner_identifier(value):
    cleaned = str(value or "").strip()
    if not cleaned:
        return False
    compact = re.sub(r"[\s\-_/.]+", "", cleaned).casefold()
    if compact and compact.isdigit() and set(compact) == {"0"}:
        return True
    return compact in PLACEHOLDER_IDENTIFIER_VALUES


def allocate_practitioner_number(*, regulatory_scope, year=None):
    scope = _clean_scope(regulatory_scope)
    year = _clean_year(year)
    prefix = SCOPE_PREFIXES[scope]

    with transaction.atomic():
        sequence, _created = (
            PractitionerNumberSequence.objects.select_for_update()
            .get_or_create(
                regulatory_scope=scope,
                year=year,
                prefix=prefix,
                defaults={
                    "next_number": 1,
                    "is_active": True,
                    "notes": "Auto-created for generated practitioner numbers.",
                },
            )
        )
        if not sequence.is_active:
            raise PractitionerNumberConfigurationError(
                f"{scope.title()} practitioner-number sequence {prefix}-{year} is not active."
            )

        number = sequence.next_number
        while practitioner_number_exists(format_practitioner_number(scope, year, number)):
            number += 1

        sequence.next_number = number + 1
        sequence.save(update_fields=["next_number", "updated_at"])

    return format_practitioner_number(scope, year, number)


def practitioner_number_exists(value):
    value = _usable_existing_number(value)
    if not value:
        return False
    variants = _identifier_variants(value)
    professional_query = Q(registration_number__in=variants) | Q(registration_no__in=variants)
    return (
        NursingProfessional.objects.filter(professional_query).exists()
        or Midwife.objects.filter(professional_query).exists()
        or NurseAide.objects.filter(professional_query).exists()
        or HealthStudent.objects.filter(professional_query).exists()
        or MedicalDoctor.objects.filter(professional_query).exists()
        or CommunityHealthWorker.objects.filter(
            professional_query | Q(community_id__in=variants)
        ).exists()
        or PracticingLicenseRecord.objects.filter(
            Q(practitioner_number__in=variants) | Q(registration_no__in=variants)
        ).exists()
        or NursingLifecycleFact.objects.filter(
            Q(practitioner_no__in=variants) | Q(registration_no__in=variants)
        ).exists()
        or RegistryArchiveRecord.objects.filter(
            Q(practitioner_number__in=variants) | Q(registration_no__in=variants)
        ).exists()
    )


def assign_missing_practitioner_numbers(*, regulatory_scope="all", year=None, dry_run=False, limit=None, created_by=None):
    scopes = _requested_scopes(regulatory_scope)
    overall = {
        "dry_run": dry_run,
        "scopes": {},
        "assigned_count": 0,
        "generated_count": 0,
        "matched_existing_count": 0,
        "skipped_count": 0,
        "batch_count": 0,
    }

    for scope in scopes:
        result = _assign_scope_missing_practitioner_numbers(
            scope=scope,
            year=year,
            dry_run=dry_run,
            limit=limit,
            created_by=created_by,
        )
        overall["scopes"][scope] = result
        for key in ("assigned_count", "generated_count", "matched_existing_count", "skipped_count", "batch_count"):
            overall[key] += result[key]
    return overall


def practitioner_number_batch_context(scope):
    scope = _clean_scope(scope)
    professional_total = 0
    professional_present = 0
    for model in SCOPE_PROFESSIONAL_MODELS[scope]:
        queryset = model.objects.all()
        professional_total += queryset.count()
        if model is CommunityHealthWorker:
            professional_present += _community_health_worker_practitioner_present_count(queryset)
        else:
            professional_present += queryset.exclude(
                Q(registration_number__isnull=True) | Q(registration_number="")
            ).count()

    imported_queryset = PracticingLicenseRecord.objects.filter(target_model__in=SCOPE_IMPORT_TARGETS[scope])
    imported_total = imported_queryset.count()
    imported_present = imported_queryset.exclude(
        Q(practitioner_number__isnull=True) | Q(practitioner_number="")
    ).count()
    prefix = SCOPE_PREFIXES[scope]
    current_year = timezone.localdate().year

    yearly_groups = defaultdict(lambda: {"total": 0, "present": 0, "generated": 0, "missing": 0, "sort_year": 0})
    for row in (
        imported_queryset.values("record_year")
        .order_by("-record_year")
        .annotate(total=Count("id"))
    ):
        valid_year = _valid_batch_year(row["record_year"], current_year)
        year_label = valid_year or "Review year"
        year_queryset = imported_queryset.filter(record_year=row["record_year"])
        present = year_queryset.exclude(Q(practitioner_number__isnull=True) | Q(practitioner_number="")).count()
        generated = year_queryset.filter(practitioner_number__startswith=prefix).count()
        yearly_groups[year_label]["total"] += row["total"]
        yearly_groups[year_label]["present"] += present
        yearly_groups[year_label]["missing"] += row["total"] - present
        yearly_groups[year_label]["generated"] += generated
        yearly_groups[year_label]["sort_year"] = valid_year or 0

    yearly_rows = [
        {"year": year_label, **values}
        for year_label, values in yearly_groups.items()
    ]
    yearly_rows.sort(key=lambda item: item["sort_year"], reverse=True)

    batch_rows = list(
        PractitionerNumberAssignmentBatch.objects.filter(regulatory_scope=scope)
        .order_by("-batch_year", "-completed_at", "-id")[:12]
    )
    sequence_rows = list(
        PractitionerNumberSequence.objects.filter(regulatory_scope=scope)
        .order_by("-year", "prefix")[:8]
    )
    return {
        "practitioner_number_scope": scope,
        "practitioner_number_prefix": prefix,
        "practitioner_number_current_year": current_year,
        "practitioner_number_professional_total": professional_total,
        "practitioner_number_professional_present": professional_present,
        "practitioner_number_professional_missing": max(professional_total - professional_present, 0),
        "practitioner_number_imported_total": imported_total,
        "practitioner_number_imported_present": imported_present,
        "practitioner_number_imported_missing": max(imported_total - imported_present, 0),
        "practitioner_number_year_rows": yearly_rows[:20],
        "practitioner_number_batch_rows": batch_rows,
        "practitioner_number_sequence_rows": sequence_rows,
    }


def _assign_scope_missing_practitioner_numbers(*, scope, year, dry_run, limit, created_by):
    existing_by_identity = _existing_numbers_by_identity(scope)
    candidates = _missing_candidates(scope, year=year)
    if limit is not None:
        candidates = candidates[: max(int(limit), 0)]

    by_identity = defaultdict(list)
    for candidate in candidates:
        if candidate.identity_key:
            by_identity[candidate.identity_key].append(candidate)

    duplicated_existing_numbers = _duplicated_existing_numbers_by_identity(existing_by_identity, candidates)
    generated_by_identity = {}
    planned = []
    skipped_count = 0
    for identity_key, identity_candidates in sorted(by_identity.items()):
        existing_number = _authoritative_existing_number(
            [candidate.existing_number for candidate in identity_candidates]
            + [existing_by_identity.get(identity_key, "")],
            disallowed_numbers=duplicated_existing_numbers,
        )
        if existing_number:
            practitioner_number = existing_number
            assignment_source = "matched_existing"
        else:
            issue_year = _identity_issue_year(identity_candidates)
            practitioner_number = generated_by_identity.get(identity_key)
            if not practitioner_number:
                practitioner_number = (
                    format_practitioner_number(scope, issue_year, len(generated_by_identity) + 1)
                    if dry_run
                    else allocate_practitioner_number(regulatory_scope=scope, year=issue_year)
                )
                generated_by_identity[identity_key] = practitioner_number
            assignment_source = "generated"

        for candidate in identity_candidates:
            planned.append((candidate, practitioner_number, assignment_source))

    if dry_run:
        by_year = defaultdict(lambda: {"assigned": 0, "generated": 0, "matched_existing": 0})
        for candidate, _number, assignment_source in planned:
            by_year[candidate.batch_year]["assigned"] += 1
            by_year[candidate.batch_year][assignment_source] += 1
        return {
            "assigned_count": len(planned),
            "generated_count": sum(1 for _candidate, _number, source in planned if source == "generated"),
            "matched_existing_count": sum(1 for _candidate, _number, source in planned if source == "matched_existing"),
            "skipped_count": skipped_count,
            "batch_count": len(by_year),
            "year_rows": _summary_year_rows(by_year),
        }

    return _apply_practitioner_number_plan(
        scope=scope,
        planned=planned,
        skipped_count=skipped_count,
        created_by=created_by,
    )


def _apply_practitioner_number_plan(*, scope, planned, skipped_count, created_by):
    by_year = defaultdict(list)
    for candidate, practitioner_number, assignment_source in planned:
        by_year[candidate.batch_year].append((candidate, practitioner_number, assignment_source))

    created_batches = []
    with transaction.atomic():
        for batch_year, assignments in sorted(by_year.items()):
            batch = PractitionerNumberAssignmentBatch.objects.create(
                regulatory_scope=scope,
                batch_year=batch_year,
                source_label="Missing practitioner number backfill",
                assigned_count=len(assignments),
                generated_count=sum(1 for _candidate, _number, source in assignments if source == "generated"),
                matched_existing_count=sum(1 for _candidate, _number, source in assignments if source == "matched_existing"),
                skipped_count=skipped_count if len(by_year) == 1 else 0,
                created_by=created_by if getattr(created_by, "pk", None) else None,
                notes="Existing practitioner numbers were preserved; blanks were matched by identity or generated from the year batch.",
            )
            detail_rows = []
            for candidate, practitioner_number, assignment_source in assignments:
                setattr(candidate.obj, candidate.field_name, practitioner_number)
                if isinstance(candidate.obj, PracticingLicenseRecord):
                    payload = dict(candidate.obj.raw_payload or {})
                    payload["_practitioner_number_assignment"] = {
                        "source": assignment_source,
                        "assigned_at": timezone.now().isoformat(),
                        "batch_year": batch_year,
                        "identity_key": candidate.identity_key,
                    }
                    candidate.obj.raw_payload = payload
                    candidate.obj.save(update_fields=[candidate.field_name, "raw_payload", "updated_at"])
                else:
                    candidate.obj.save(update_fields=[candidate.field_name, "updated_at"])

                detail_rows.append(PractitionerNumberAssignment(
                    batch=batch,
                    content_type=ContentType.objects.get_for_model(candidate.obj.__class__),
                    object_id=candidate.obj.pk,
                    source_model=candidate.source_model,
                    source_reference=candidate.source_reference,
                    record_year=candidate.batch_year,
                    full_name=candidate.full_name[:255],
                    registration_no=candidate.registration_no[:100],
                    practitioner_number=practitioner_number,
                    assignment_source=assignment_source,
                    identity_key=candidate.identity_key[:255],
                ))
            PractitionerNumberAssignment.objects.bulk_create(detail_rows, batch_size=1000)
            batch.completed_at = timezone.now()
            batch.save(update_fields=["completed_at"])
            created_batches.append(batch)

    return {
        "assigned_count": len(planned),
        "generated_count": sum(1 for _candidate, _number, source in planned if source == "generated"),
        "matched_existing_count": sum(1 for _candidate, _number, source in planned if source == "matched_existing"),
        "skipped_count": skipped_count,
        "batch_count": len(created_batches),
        "year_rows": [
            {
                "year": batch.batch_year,
                "assigned": batch.assigned_count,
                "generated": batch.generated_count,
                "matched_existing": batch.matched_existing_count,
            }
            for batch in created_batches
        ],
    }


def _missing_candidates(scope, *, year=None):
    candidates = []
    current_year = timezone.localdate().year
    for model in SCOPE_PROFESSIONAL_MODELS[scope]:
        queryset = model.objects.filter(Q(registration_number__isnull=True) | Q(registration_number="")).order_by("pk")
        for obj in queryset.iterator(chunk_size=1000):
            batch_year = _professional_batch_year(obj, current_year)
            if year and batch_year != int(year):
                continue
            full_name = _professional_full_name(obj)
            existing_number = _professional_existing_number(obj)
            candidates.append(PractitionerNumberCandidate(
                scope=scope,
                obj=obj,
                field_name="registration_number",
                identity_key=_identity_key(
                    scope,
                    registration_no=getattr(obj, "registration_no", ""),
                    full_name=full_name,
                    date_of_birth=getattr(obj, "date_of_birth", None),
                    fallback=f"live:{model._meta.model_name}:{obj.pk}",
                ),
                batch_year=batch_year,
                full_name=full_name,
                registration_no=str(getattr(obj, "registration_no", "") or "").strip(),
                source_model=model.__name__,
                source_reference=f"live:{model._meta.model_name}:{obj.pk}",
                existing_number=existing_number,
            ))

    imported_queryset = (
        PracticingLicenseRecord.objects.filter(
            target_model__in=SCOPE_IMPORT_TARGETS[scope],
        )
        .filter(Q(practitioner_number__isnull=True) | Q(practitioner_number=""))
        .select_related("batch")
        .order_by("record_year", "id")
    )
    if year:
        imported_queryset = imported_queryset.filter(record_year=int(year))
    for record in imported_queryset.iterator(chunk_size=2000):
        batch_year = _record_batch_year(record, current_year)
        candidates.append(PractitionerNumberCandidate(
            scope=scope,
            obj=record,
            field_name="practitioner_number",
            identity_key=_identity_key(
                scope,
                registration_no=record.registration_no,
                full_name=record.full_name,
                date_of_birth=record.date_of_birth,
                fallback=f"import:{record.pk}",
            ),
            batch_year=batch_year,
            full_name=record.full_name or "",
            registration_no=record.registration_no or "",
            source_model="PracticingLicenseRecord",
            source_reference=f"batch:{record.batch_id}:row:{record.source_row}",
        ))
    return candidates


def _existing_numbers_by_identity(scope):
    existing = {}
    for model in SCOPE_PROFESSIONAL_MODELS[scope]:
        queryset = model.objects.exclude(
            Q(registration_number__isnull=True) | Q(registration_number="")
        ).order_by("pk")
        if model is CommunityHealthWorker:
            queryset = model.objects.filter(
                Q(registration_number__isnull=False) & ~Q(registration_number="")
                | Q(community_id__isnull=False) & ~Q(community_id="")
            ).order_by("pk")
        for obj in queryset.iterator(chunk_size=1000):
            number = _professional_existing_number(obj)
            if not number:
                continue
            full_name = _professional_full_name(obj)
            key = _identity_key(
                scope,
                registration_no=getattr(obj, "registration_no", ""),
                full_name=full_name,
                date_of_birth=getattr(obj, "date_of_birth", None),
                fallback=f"live:{model._meta.model_name}:{obj.pk}",
            )
            _remember_existing(existing, key, number)

    imported_queryset = (
        PracticingLicenseRecord.objects.filter(target_model__in=SCOPE_IMPORT_TARGETS[scope])
        .exclude(Q(practitioner_number__isnull=True) | Q(practitioner_number=""))
        .order_by("id")
    )
    for record in imported_queryset.iterator(chunk_size=2000):
        key = _identity_key(
            scope,
            registration_no=record.registration_no,
            full_name=record.full_name,
            date_of_birth=record.date_of_birth,
            fallback=f"import:{record.pk}",
        )
        _remember_existing(existing, key, record.practitioner_number)
    return existing


def _authoritative_existing_number(numbers, *, disallowed_numbers=None):
    disallowed_numbers = disallowed_numbers or set()
    cleaned = [
        number
        for number in (_usable_existing_number(number) for number in numbers)
        if number and number not in disallowed_numbers
    ]
    if not cleaned:
        return ""
    manual = [number for number in cleaned if not is_generated_practitioner_number(number)]
    return manual[0] if manual else cleaned[0]


def _remember_existing(mapping, key, number):
    number = _usable_existing_number(number)
    if not key or not number:
        return
    current = mapping.get(key)
    if not current or (is_generated_practitioner_number(current) and not is_generated_practitioner_number(number)):
        mapping[key] = number


def _duplicated_existing_numbers_by_identity(existing_by_identity, candidates):
    identity_keys_by_number = defaultdict(set)
    for identity_key, number in existing_by_identity.items():
        usable_number = _usable_existing_number(number)
        if usable_number and identity_key:
            identity_keys_by_number[usable_number].add(identity_key)
    for candidate in candidates:
        usable_number = _usable_existing_number(candidate.existing_number)
        if usable_number and candidate.identity_key:
            identity_keys_by_number[usable_number].add(candidate.identity_key)
    return {
        number
        for number, identity_keys in identity_keys_by_number.items()
        if len(identity_keys) > 1
    }


def _usable_existing_number(value):
    value = str(value or "").strip()
    if not value or is_placeholder_practitioner_identifier(value):
        return ""
    return value


def _identity_issue_year(candidates):
    years = [candidate.batch_year for candidate in candidates if candidate.batch_year]
    return min(years) if years else timezone.localdate().year


def _summary_year_rows(by_year):
    return [
        {
            "year": year,
            "assigned": values["assigned"],
            "generated": values["generated"],
            "matched_existing": values["matched_existing"],
        }
        for year, values in sorted(by_year.items(), reverse=True)
    ]


def _professional_existing_number(obj):
    value = _usable_existing_number(getattr(obj, "registration_number", ""))
    if value:
        return value
    if isinstance(obj, CommunityHealthWorker):
        return _usable_existing_number(getattr(obj, "community_id", ""))
    return ""


def _community_health_worker_practitioner_present_count(queryset):
    present = 0
    for obj in queryset.only("registration_number", "community_id").iterator(chunk_size=1000):
        if _professional_existing_number(obj):
            present += 1
    return present


def _professional_full_name(obj):
    parts = [
        getattr(obj, "first_name", ""),
        getattr(obj, "middle_name", ""),
        getattr(obj, "last_name", ""),
    ]
    return " ".join(part for part in (str(value or "").strip() for value in parts) if part)


def _professional_batch_year(obj, current_year):
    for field_name in ("date_issued", "created_at", "updated_at", "license_expiry_date"):
        value = getattr(obj, field_name, None)
        if value:
            year = _valid_batch_year(value.year, current_year)
            if year:
                return year
    return current_year


def _record_batch_year(record, current_year):
    if record.record_year:
        year = _valid_batch_year(record.record_year, current_year)
        if year:
            return year
    for field_name in ("issued_date", "payment_date", "created_at", "updated_at"):
        value = getattr(record, field_name, None)
        if value:
            year = _valid_batch_year(value.year, current_year)
            if year:
                return year
    return current_year


def _identity_key(scope, *, registration_no, full_name, date_of_birth, fallback):
    registration_key = "" if is_placeholder_practitioner_identifier(registration_no) else _normal_identifier(registration_no)
    if registration_key:
        return f"{scope}:registration:{registration_key}"

    name_key = _normal_identifier(full_name)
    if name_key and date_of_birth:
        return f"{scope}:name-dob:{name_key}:{date_of_birth.isoformat()}"
    if name_key:
        return f"{scope}:name:{name_key}"
    return f"{scope}:{fallback}"


def _normal_identifier(value):
    return " ".join(str(value or "").strip().split()).casefold()


def _identifier_variants(value):
    value = str(value or "").strip()
    if not value or is_placeholder_practitioner_identifier(value):
        return set()
    compact = value.replace(" ", "").replace("-", "").replace("/", "")
    variants = {value, value.replace("-", " "), value.replace(" ", "-"), compact}
    match = re.match(r"^([A-Za-z-]+)[-/ ]+(\d{4})[-/ ]+0*(\d+)$", value)
    if match:
        prefix, year, number = match.groups()
        variants.add(f"{prefix.upper()}-{year}-{int(number):06d}")
        variants.add(f"{prefix.upper()} {year} {int(number)}")
    return {item for item in variants if item}


def _clean_scope(scope):
    scope = str(scope or "").strip().lower()
    if scope not in SCOPE_CHOICES:
        raise PractitionerNumberConfigurationError("Practitioner numbers must use either nursing or medical scope.")
    return scope


def _requested_scopes(scope):
    scope = str(scope or "all").strip().lower()
    if scope == "all":
        return [NURSING_SCOPE, MEDICAL_SCOPE]
    return [_clean_scope(scope)]


def _clean_year(year):
    if year in (None, ""):
        return timezone.localdate().year
    return _valid_batch_year(year, timezone.localdate().year) or timezone.localdate().year


def _valid_batch_year(year, current_year):
    try:
        year = int(year)
    except (TypeError, ValueError):
        return None
    if 1900 <= year <= current_year + 1:
        return year
    return None
