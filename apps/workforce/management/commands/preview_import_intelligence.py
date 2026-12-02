"""Preview a CSV or Excel schema without modifying platform data."""

import json
from pathlib import Path

import pandas as pd
from django.core.management.base import BaseCommand, CommandError

from apps.workforce.services.import_intelligence import FIELD_ALIASES, build_preview_report, normalise_label, proposed_mapping_profile, recognised_structural_tokens, schema_fingerprint


HEADER_SCAN_ROWS = 10
HEADER_LABELS = {normalise_label(label) for aliases in FIELD_ALIASES.values() for label in aliases} | {"name", "names", "full_name", "provisional", "full_registration", "practitioner_no"}


class Command(BaseCommand):
    help = "Preview import scope and field mappings. It never writes to the platform database or starts an importer."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True)
        parser.add_argument("--sheet", default="")
        parser.add_argument("--rows", type=int, default=100)
        parser.add_argument("--approved-profile", default="")
        parser.add_argument("--output", default="")
        parser.add_argument("--proposed-profile-output", default="")
        parser.add_argument(
            "--heo-cleansing",
            action="store_true",
            help="Add the Medical Board HEO-only cleansing and staging-alignment preview; never imports rows.",
        )
        parser.add_argument(
            "--compare-existing",
            action="store_true",
            help="With --heo-cleansing, read existing HEO staging identifiers for aggregate exact-match counts only.",
        )

    @staticmethod
    def _read_json(path_value, label):
        if not path_value:
            return None
        path = Path(path_value)
        if not path.is_file():
            raise CommandError(f"{label} not found: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CommandError(f"{label} is not valid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise CommandError(f"{label} must be a JSON object.")
        return payload

    @staticmethod
    def _header_index(raw):
        scores = [(index, len({normalise_label(value) for value in row.tolist() if not pd.isna(value)} & HEADER_LABELS)) for index, row in raw.iloc[:HEADER_SCAN_ROWS].iterrows()]
        index, score = max(scores, key=lambda item: item[1], default=(0, 0))
        return index if score >= 2 else 0

    def _frames(self, path, sheet, rows):
        if not 1 <= rows <= 1000:
            raise CommandError("--rows must be between 1 and 1000.")
        try:
            if path.suffix.lower() == ".csv":
                if sheet:
                    raise CommandError("--sheet is only available for Excel workbooks.")
                return {"CSV": (pd.read_csv(path, nrows=rows), 1, set())}
            if path.suffix.lower() not in {".xls", ".xlsx", ".xlsm"}:
                raise CommandError("Only CSV, XLS, XLSX and XLSM files are supported.")
            names = [sheet] if sheet else pd.ExcelFile(path).sheet_names
            result = {}
            for name in names:
                raw = pd.read_excel(path, sheet_name=name, header=None, nrows=rows + HEADER_SCAN_ROWS)
                index = self._header_index(raw)
                headers = [value if not pd.isna(value) else f"Unnamed: {column}" for column, value in enumerate(raw.iloc[index].tolist())]
                frame = raw.iloc[index + 1:index + 1 + rows].copy(); frame.columns = headers
                result[name] = (frame, index + 1, recognised_structural_tokens(raw.iloc[:index].to_numpy().ravel().tolist()))
            return result
        except (OSError, ValueError, ImportError) as exc:
            raise CommandError(f"Could not read import file safely: {exc}") from exc

    @staticmethod
    def _matching_profile(payload, headers, sheet_name):
        if not payload:
            return None
        fingerprint = schema_fingerprint(headers, sheet_name=sheet_name)
        if payload.get("schema_fingerprint") == fingerprint:
            return payload
        return next((profile for profile in payload.get("profiles", []) if isinstance(profile, dict) and profile.get("schema_fingerprint") == fingerprint), None)

    @staticmethod
    def _write(path_value, payload, label):
        path = Path(path_value)
        if path.exists():
            raise CommandError(f"Refusing to overwrite existing {label}: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"Import file not found: {path}")
        profiles = self._read_json(options["approved_profile"], "Approved profile")
        reports = []
        for sheet, (frame, header_row, structural_tokens) in self._frames(path, options["sheet"], options["rows"]).items():
            headers = list(frame.columns)
            reports.append(build_preview_report(headers, frame.fillna("").to_dict(orient="records"), sheet_name=str(sheet), source_name=path.name, header_row=header_row, structural_tokens=structural_tokens, approved_profile=self._matching_profile(profiles, headers, str(sheet))))
        payload = {"preview_only": True, "database_writes": False, "automatic_promotion": False, "source_file_name": path.name, "sheet_reports": reports}
        if options["heo_cleansing"]:
            from apps.workforce.services.heo_import_cleansing import HEOPreviewError, analyse_heo_workbook

            try:
                payload["heo_cleansing"] = analyse_heo_workbook(
                    path,
                    compare_existing=options["compare_existing"],
                )
            except HEOPreviewError as exc:
                raise CommandError(f"HEO cleansing preview could not run: {exc}") from exc
        if options["output"]:
            self._write(options["output"], payload, "preview report")
            self.stdout.write(self.style.SUCCESS(f"Wrote preview report: {options['output']}"))
        if options["proposed_profile_output"]:
            proposals = [proposed_mapping_profile(report) for report in reports if report["target"]["target_model"]]
            if not proposals:
                raise CommandError("No unambiguous sheet produced a proposed mapping profile; no profile file was written.")
            self._write(options["proposed_profile_output"], {"profile_bundle_version": "1.0", "approval_status": "proposed", "profiles": proposals}, "proposed profile bundle")
        self.stdout.write(self.style.SUCCESS("Import Intelligence preview complete (no database writes)."))
        if not options["output"]:
            self.stdout.write(json.dumps(payload, indent=2, sort_keys=True))
