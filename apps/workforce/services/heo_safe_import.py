"""Controlled, idempotent HEO staging import for Medical Board workbooks.

This importer never creates a live professional profile.  It accepts only
review-approved workbook schemas, stages only unambiguous rows with a durable
identifier, and records aggregate outcomes for all skipped or quarantined
rows.  Names are evidence, never an identity key.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction
from django.utils import timezone
from openpyxl import load_workbook

from apps.common.models import DuplicateReviewQueue
from apps.workforce.models import DataImportBatch, ImportedWorkbookSheet, PracticingLicenseRecord
from apps.workforce.services.heo_import_cleansing import (
    HEO_CATEGORY,
    HEO_DESTINATION,
    HEO_FORM_CODE,
    HEO_SCOPE,
    HEO_TARGET,
    HEOPreviewError,
    _find_header,
    _identifier,
    _normal,
    _record_type,
    _row_disposition,
    _text,
    _value,
    _year,
)
from apps.workforce.services.import_intelligence import schema_fingerprint


class HEOSafeImportError(ValueError):
    """Raised before a controlled HEO import can alter staging records."""


def workbook_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _meaningful_identifier(value) -> str:
    identifier = _identifier(value)
    if not identifier or not any(character.isdigit() for character in identifier):
        return ""
    return identifier


def _identity_key(identifier: str) -> str:
    return sha256(f"{HEO_FORM_CODE}|{HEO_SCOPE}|other|{identifier}".encode("utf-8")).hexdigest()


def _safe_profile_bundle(path_value, approval_reference: str) -> frozenset[str]:
    """Read only explicit, Medical Board HEO structural approvals from JSON."""

    if not path_value:
        return frozenset()
    path = Path(path_value)
    if not path.is_file():
        raise HEOSafeImportError(f"Approved HEO profile not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HEOSafeImportError(f"Approved HEO profile is not valid JSON: {exc}") from exc
    if isinstance(payload, dict):
        profiles = payload.get("profiles", [payload])
    elif isinstance(payload, list):
        profiles = payload
    else:
        raise HEOSafeImportError("Approved HEO profile must be a JSON object, list, or profiles bundle.")
    if not isinstance(profiles, list):
        raise HEOSafeImportError("Approved HEO profile bundle must contain a profiles list.")

    approved = {
        str(profile.get("schema_fingerprint"))
        for profile in profiles
        if isinstance(profile, dict)
        and profile.get("approval_status") == "approved"
        and profile.get("approval_reference") == approval_reference
        and profile.get("learning_scope") == "structural_schema_only"
        and profile.get("office_scope") == "medical"
        and profile.get("record_classification") == "alliedhealth"
        and profile.get("schema_fingerprint")
    }
    return frozenset(approved)


class HEOSafeWorkbookImporter:
    """Build a no-write plan first, then apply the reviewed HEO staging rows."""

    def __init__(self, workbook_path, *, approval_reference="", approved_schema_fingerprints=frozenset()):
        self.path = Path(workbook_path)
        self.approval_reference = _text(approval_reference)
        self.approved_schema_fingerprints = frozenset(approved_schema_fingerprints)
        self._prepared_rows: list[dict] = []
        self._eligible_rows: list[dict] = []
        self._existing_conflicts: list[dict] = []
        self._sheet_details: dict[str, dict] = {}

    @classmethod
    def from_approved_profile(cls, workbook_path, *, approval_profile="", approval_reference=""):
        return cls(
            workbook_path,
            approval_reference=approval_reference,
            approved_schema_fingerprints=_safe_profile_bundle(approval_profile, _text(approval_reference)),
        )

    def _existing_by_identifier(self):
        references = defaultdict(list)
        queryset = PracticingLicenseRecord.objects.filter(
            target_model="other",
            category__icontains="health extension officer",
        ).only("id", "full_name", "registration_no", "practitioner_number", "import_identity_key")
        for record in queryset.iterator(chunk_size=1000):
            for reference in {
                _meaningful_identifier(record.registration_no),
                _meaningful_identifier(record.practitioner_number),
            } - {""}:
                references[reference].append({
                    "id": record.id,
                    "name": _normal(record.full_name),
                    "identity_key": record.import_identity_key or "",
                })
        return references

    def _read_candidates(self):
        if not self.path.is_file():
            raise HEOSafeImportError(f"HEO workbook not found: {self.path}")
        try:
            workbook = load_workbook(self.path, read_only=True, data_only=True)
        except (OSError, ValueError) as exc:
            raise HEOSafeImportError(f"HEO workbook could not be read safely: {exc}") from exc

        candidates = []
        try:
            for worksheet in workbook.worksheets:
                header_row, headers, mapping = _find_header(worksheet)
                sheet = {
                    "sheet_name": worksheet.title,
                    "status": "ready" if header_row else "quarantined",
                    "header_row": header_row,
                    "schema_fingerprint": schema_fingerprint(headers, sheet_name=worksheet.title) if header_row else "",
                    "raw_rows": max((worksheet.max_row or 0) - (header_row or 0), 0),
                    "candidate_rows": 0,
                    "eligible_new": 0,
                    "skipped_existing": 0,
                    "duplicate_source_rows": 0,
                    "quarantined_rows": 0,
                    "quality_flags": Counter(),
                }
                self._sheet_details[worksheet.title] = sheet
                if not header_row:
                    sheet["quality_flags"]["unrecognised_heo_schema"] += 1
                    continue
                for row_number, row in enumerate(
                    worksheet.iter_rows(min_row=header_row + 1, values_only=True),
                    start=header_row + 1,
                ):
                    disposition, reason = _row_disposition(row, mapping)
                    if disposition != "candidate":
                        if disposition == "quarantine":
                            sheet["quarantined_rows"] += 1
                        if reason:
                            sheet["quality_flags"][reason] += 1
                        continue
                    sheet["candidate_rows"] += 1
                    practitioner = _meaningful_identifier(_value(row, mapping, "practitioner_number"))
                    full_registration = _meaningful_identifier(_value(row, mapping, "full_registration_no"))
                    provisional = _meaningful_identifier(_value(row, mapping, "provisional_registration_no"))
                    if full_registration and provisional:
                        sheet["quarantined_rows"] += 1
                        sheet["quality_flags"]["conflicting_full_and_provisional_registration"] += 1
                        continue
                    primary_identifier = practitioner or full_registration
                    if not primary_identifier:
                        sheet["quarantined_rows"] += 1
                        sheet["quality_flags"]["missing_reliable_practitioner_or_full_registration_identifier"] += 1
                        continue
                    record_year = _year(_value(row, mapping, "next_due_date"))
                    if not record_year or not 1950 <= record_year <= timezone.localdate().year + 1:
                        sheet["quarantined_rows"] += 1
                        sheet["quality_flags"]["missing_or_invalid_record_year"] += 1
                        continue
                    full_name = _text(_value(row, mapping, "full_name"))
                    candidates.append({
                        "sheet_name": worksheet.title,
                        "source_row": row_number,
                        "source_number": _text(_value(row, mapping, "source_number")),
                        "schema_fingerprint": sheet["schema_fingerprint"],
                        "full_name": full_name,
                        "normal_name": _normal(full_name),
                        "practitioner_number": practitioner,
                        "registration_no": full_registration,
                        "provisional_registration_no": provisional,
                        "references": {reference for reference in (practitioner, full_registration, provisional) if reference},
                        "primary_identifier": primary_identifier,
                        "record_type": _record_type(row, mapping),
                        "record_year": record_year,
                        "qualification_name": _text(_value(row, mapping, "qualification_name")),
                        "import_identity_key": _identity_key(primary_identifier),
                    })
        finally:
            workbook.close()
        return candidates

    @staticmethod
    def _connected_components(rows):
        parent = list(range(len(rows)))

        def find(index):
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(left, right):
            left, right = find(left), find(right)
            if left != right:
                parent[right] = left

        first_seen = {}
        for index, row in enumerate(rows):
            for reference in row["references"]:
                if reference in first_seen:
                    union(index, first_seen[reference])
                else:
                    first_seen[reference] = index
        components = defaultdict(list)
        for index, row in enumerate(rows):
            components[find(index)].append(row)
        return list(components.values())

    def build_plan(self):
        self._prepared_rows = self._read_candidates()
        self._eligible_rows = []
        self._existing_conflicts = []
        checksum = workbook_sha256(self.path)
        existing_by_identifier = self._existing_by_identifier()
        existing_identity_keys = set(
            PracticingLicenseRecord.objects.filter(
                import_identity_key__in={row["import_identity_key"] for row in self._prepared_rows}
            ).values_list("import_identity_key", flat=True)
        )
        statistics = Counter()

        for component in self._connected_components(self._prepared_rows):
            component.sort(key=lambda row: (row["sheet_name"], row["source_row"]))
            names = {row["normal_name"] for row in component}
            types = {row["record_type"] for row in component}
            if len(component) > 1 and (len(names) != 1 or len(types) != 1):
                for row in component:
                    self._sheet_details[row["sheet_name"]]["quarantined_rows"] += 1
                    self._sheet_details[row["sheet_name"]]["quality_flags"]["conflicting_identifier_within_workbook"] += 1
                statistics["quarantined_conflicting_identifier_within_workbook"] += len(component)
                continue

            row = component[0]
            if len(component) > 1:
                duplicate_count = len(component) - 1
                for duplicate in component[1:]:
                    self._sheet_details[duplicate["sheet_name"]]["duplicate_source_rows"] += 1
                statistics["duplicate_source_rows_skipped"] += duplicate_count

            matching_records = {
                item["id"]: item
                for reference in row["references"]
                for item in existing_by_identifier.get(reference, [])
            }
            if matching_records or row["import_identity_key"] in existing_identity_keys:
                existing_names = {item["name"] for item in matching_records.values()}
                if matching_records and (len(existing_names) != 1 or row["normal_name"] not in existing_names):
                    self._sheet_details[row["sheet_name"]]["quarantined_rows"] += 1
                    self._sheet_details[row["sheet_name"]]["quality_flags"]["conflicting_existing_identifier"] += 1
                    self._existing_conflicts.append({
                        "row": row,
                        "existing_ids": sorted(matching_records),
                    })
                    statistics["quarantined_conflicting_existing_identifier"] += 1
                    continue
                self._sheet_details[row["sheet_name"]]["skipped_existing"] += 1
                statistics["existing_identifier_skipped"] += 1
                continue

            self._eligible_rows.append(row)
            self._sheet_details[row["sheet_name"]]["eligible_new"] += 1
            statistics["eligible_new_records"] += 1

        schema_fingerprints = {
            sheet["schema_fingerprint"]
            for sheet in self._sheet_details.values()
            if sheet["schema_fingerprint"]
        }
        missing_approvals = sorted(schema_fingerprints - self.approved_schema_fingerprints)
        unrecognised_sheets = sorted(
            sheet["sheet_name"]
            for sheet in self._sheet_details.values()
            if not sheet["schema_fingerprint"]
        )
        for sheet in self._sheet_details.values():
            sheet["quality_flags"] = dict(sorted(sheet["quality_flags"].items()))

        return {
            "preview_only": True,
            "database_writes": False,
            "source_file_name": self.path.name,
            "source_sha256": checksum,
            "classification": {
                "office_scope": "Medical Board",
                "scope_key": HEO_SCOPE,
                "record_classification": HEO_TARGET,
                "form_code": HEO_FORM_CODE,
                "destination": HEO_DESTINATION,
            },
            "approval": {
                "approval_reference": self.approval_reference,
                "approved_schema_fingerprint_count": len(self.approved_schema_fingerprints),
                "missing_schema_fingerprints": missing_approvals,
                "unrecognised_sheets": unrecognised_sheets,
                "ready_to_apply": bool(self.approval_reference and not missing_approvals and not unrecognised_sheets),
            },
            "statistics": {
                "candidate_rows": sum(sheet["candidate_rows"] for sheet in self._sheet_details.values()),
                "eligible_new_records": statistics["eligible_new_records"],
                "existing_identifier_skipped": statistics["existing_identifier_skipped"],
                "duplicate_source_rows_skipped": statistics["duplicate_source_rows_skipped"],
                "quarantined_conflicting_existing_identifier": statistics["quarantined_conflicting_existing_identifier"],
                "quarantined_conflicting_identifier_within_workbook": statistics["quarantined_conflicting_identifier_within_workbook"],
                "quarantined_rows": sum(sheet["quarantined_rows"] for sheet in self._sheet_details.values()),
            },
            "sheet_reports": list(self._sheet_details.values()),
            "safety_notes": [
                "No live professional profile is created or updated.",
                "Existing identifiers are skipped; conflicting identifiers are quarantined for review.",
                "Rows without a reliable practitioner or full-registration identifier are quarantined.",
                "The source checksum and import identity key make approved imports idempotent.",
            ],
        }

    def _require_apply_approval(self, plan):
        if not self.approval_reference:
            raise HEOSafeImportError("--apply requires an explicit approval reference.")
        approval = plan["approval"]
        if approval["missing_schema_fingerprints"] or approval["unrecognised_sheets"]:
            raise HEOSafeImportError(
                "--apply requires an approved HEO profile for every recognised sheet and no unrecognised sheets."
            )
        if not approval["ready_to_apply"]:
            raise HEOSafeImportError("The HEO import plan is not approved for application.")

    def apply(self, plan=None):
        plan = plan or self.build_plan()
        self._require_apply_approval(plan)
        checksum = plan["source_sha256"]
        if DataImportBatch.objects.filter(source_sha256=checksum).exists():
            raise HEOSafeImportError("This exact HEO workbook checksum has already been registered; no rows were written.")

        created_by_sheet = Counter()
        concurrent_duplicates = 0
        queue_created = 0
        try:
            with transaction.atomic():
                if DataImportBatch.objects.select_for_update().filter(source_sha256=checksum).exists():
                    raise HEOSafeImportError("This exact HEO workbook is already running or completed; no rows were written.")
                try:
                    with transaction.atomic():
                        batch = DataImportBatch.objects.create(
                            source_file_name=self.path.name,
                            source_file_path=str(self.path),
                            source_sha256=checksum,
                            source_kind="medical_board_heo_safe",
                            status="running",
                            total_sheets=len(self._sheet_details),
                            total_rows=len(self._prepared_rows),
                            summary={"approval_reference": self.approval_reference, "import_mode": "controlled_heo_staging"},
                        )
                except IntegrityError as exc:
                    raise HEOSafeImportError("This exact HEO workbook is already registered; no rows were written.") from exc

                sheets = {
                    name: ImportedWorkbookSheet.objects.create(
                        batch=batch,
                        sheet_name=name,
                        sheet_type="medical_board_heo_safe",
                        status="processed" if detail["schema_fingerprint"] else "skipped",
                        raw_rows=detail["raw_rows"],
                        notes="Controlled HEO staging import; no live professional profile created.",
                        metadata={
                            "schema_fingerprint": detail["schema_fingerprint"],
                            "approval_reference": self.approval_reference,
                            "quality_flags": detail["quality_flags"],
                        },
                    )
                    for name, detail in self._sheet_details.items()
                }
                for row in self._eligible_rows:
                    try:
                        with transaction.atomic():
                            PracticingLicenseRecord.objects.create(
                                batch=batch,
                                sheet=sheets[row["sheet_name"]],
                                record_type=row["record_type"],
                                target_model="other",
                                source_sheet_name=row["sheet_name"],
                                source_row=row["source_row"],
                                record_year=row["record_year"],
                                full_name=row["full_name"],
                                registration_no=row["registration_no"],
                                practitioner_number=row["practitioner_number"],
                                qualification_name=row["qualification_name"],
                                category=HEO_CATEGORY,
                                raw_payload={
                                    "form_code": HEO_FORM_CODE,
                                    "office_scope": HEO_SCOPE,
                                    "source_file_name": self.path.name,
                                    "source_file_sha256": checksum,
                                    "source_sheet": row["sheet_name"],
                                    "source_row": row["source_row"],
                                    "source_number": row["source_number"],
                                    "source_schema_fingerprint": row["schema_fingerprint"],
                                    "approval_reference": self.approval_reference,
                                    "provisional_registration_no": row["provisional_registration_no"],
                                },
                                import_identity_key=row["import_identity_key"],
                            )
                    except IntegrityError:
                        concurrent_duplicates += 1
                        continue
                    created_by_sheet[row["sheet_name"]] += 1

                content_type = ContentType.objects.get_for_model(PracticingLicenseRecord)
                for conflict in self._existing_conflicts:
                    existing_ids = conflict["existing_ids"]
                    if not existing_ids:
                        continue
                    row = conflict["row"]
                    review_key = sha256(
                        f"heo-safe-import:{checksum}:{row['primary_identifier']}:{','.join(map(str, existing_ids))}".encode("utf-8")
                    ).hexdigest()
                    DuplicateReviewQueue.objects.create(
                        content_type=content_type,
                        object_id=existing_ids[0],
                        similarity_score=0.99,
                        status="pending",
                        suspected_duplicate={
                            "audit_type": "heo_existing_identifier_conflict",
                            "review_key": review_key,
                            "source_file_sha256": checksum,
                            "source_sheet": row["sheet_name"],
                            "source_row": row["source_row"],
                            "identifier_hash": sha256(row["primary_identifier"].encode("utf-8")).hexdigest(),
                            "existing_record_ids": existing_ids,
                            "resolution": "authorised_reviewer_required_no_automatic_merge_or_overwrite",
                        },
                    )
                    queue_created += 1

                for name, sheet in sheets.items():
                    detail = self._sheet_details[name]
                    sheet.imported_rows = created_by_sheet[name]
                    sheet.skipped_rows = detail["candidate_rows"] - created_by_sheet[name]
                    sheet.save(update_fields=["imported_rows", "skipped_rows"])
                summary = {
                    **plan["statistics"],
                    "approval_reference": self.approval_reference,
                    "source_sha256": checksum,
                    "records_created": sum(created_by_sheet.values()),
                    "concurrent_duplicate_rows_skipped": concurrent_duplicates,
                    "existing_identifier_conflict_reviews_created": queue_created,
                    "no_live_profile_created": True,
                }
                batch.status = "completed"
                batch.processed_sheets = len(sheets)
                batch.processed_rows = sum(created_by_sheet.values())
                batch.summary = summary
                batch.completed_at = timezone.now()
                batch.save(update_fields=["status", "processed_sheets", "processed_rows", "summary", "completed_at"])
        except IntegrityError as exc:
            raise HEOSafeImportError("The HEO import could not complete safely; its transaction was rolled back.") from exc

        result = dict(plan)
        result.update({
            "preview_only": False,
            "database_writes": True,
            "batch_id": batch.id,
            "records_created": sum(created_by_sheet.values()),
            "concurrent_duplicate_rows_skipped": concurrent_duplicates,
            "existing_identifier_conflict_reviews_created": queue_created,
        })
        return result
