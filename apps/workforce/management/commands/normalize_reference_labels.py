"""Normalize established Cadre, Facility and Institution label variants.

This is intentionally a conservative maintenance command.  It merges only
known aliases and exact punctuation/case variants; uncertain fuzzy matches are
left untouched for a data steward to review.
"""

from __future__ import annotations

from collections import defaultdict
from math import log1p

from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db import IntegrityError, transaction
from django.db.models import Count, Sum

from apps.dashboard.models import (
    NursingCadreStageMetric,
    NursingFacilityCadreYearMetric,
    NursingInstitutionCadreYearMetric,
    NursingLifecycleFact,
    NursingPractitionerIndex,
    NursingAnalyticsSnapshot,
    RegistryArchiveRecord,
)
from apps.dashboard.report_freshness import mark_report_data_changed
from apps.workforce.models import (
    AuditLog,
    Cadre,
    CredentialVerification,
    Facility,
    PracticingLicenseRecord,
    Qualification,
    TrainingInstitution,
)
from apps.workforce.services.reference_normalization import (
    canonical_cadre_label,
    canonical_facility_label,
    canonical_institution_label,
    clean_reference_text,
    infer_reference_scope,
    reference_key,
)


# These are the high-confidence, reviewed master-record merges.  The names are
# intentionally kept separate from the broader display aliases so that an
# ambiguous historical school is never merged just because it looks similar.
MASTER_INSTITUTION_RULES = (
    ("St. Gerard's", ("St.Gerards", "St. Gerards", "St. Geards")),
    ("St. Gerard's CHWTS", ("St Gerards Chwts",)),
    (
        "St. Margaret's",
        (
            "St. Margarets", "St. Margarets'", "St. Margaret'S", "St. Margrets",
            "St. Margret'S", "St.Margaret", "St. Margaret", "Sr. Margaret'S",
        ),
    ),
    ("Mt. Ambra", ("Mt Ambra", "Mt, Ambra", "Mt. Amba")),
    ("Apiasets Chwts Ncd", ("Apiasets Chwts N.C.D.",)),
    ("Kugumanda Foursquare Chwts", ("Kugumandafoursquare Chwts", "Kugumanda Forsquare Chwts")),
    ("Rumginae", ("Rumbinae", "Runginae")),
    ("Tinsley", ("Tingsley", "Tnsley")),
    ("Raihu Chwts", ("Raihu Chts",)),
    ("Immanuel", ("Immanel",)),
)


def _rules_to_aliases(rules):
    aliases = {}
    for canonical, values in rules:
        for value in values:
            aliases[reference_key(value)] = reference_key(canonical)
    return aliases


MASTER_INSTITUTION_ALIASES = _rules_to_aliases(MASTER_INSTITUTION_RULES)


def _text_quality(value):
    """Rank a formatting variant without trying to infer a different name."""
    text = clean_reference_text(value)
    words = [word for word in text.replace("'", " ").split() if word]
    titled = sum(word[:1].isupper() or word.isupper() for word in words)
    return (
        1 if text == str(value or "").strip() else 0,
        1 if not text.startswith(("-", ".", ",")) else 0,
        1 if not text.isupper() else 0,
        titled / max(len(words), 1),
        -sum(text.count(char) for char in ("..", ",,")),
    )


def _preferred_label(candidates):
    """Pick the best display form from ``[(label, frequency), ...]``."""
    counts = defaultdict(int)
    for label, count in candidates:
        counts[clean_reference_text(label)] += int(count or 0)
    return max(
        counts,
        key=lambda label: (
            _text_quality(label),
            log1p(counts[label]),
            len(label),
            label.casefold(),
        ),
    )


def _build_label_map(rows, *, label_field, normalizer, context):
    """Build exact-key display maps while retaining each record's context."""
    groups = defaultdict(list)
    source_rows = []
    for row in rows:
        source = clean_reference_text(row.get(label_field))
        if not source:
            continue
        normalized = clean_reference_text(normalizer(row))
        scope_key = tuple(context(row))
        group_key = (reference_key(normalized), *scope_key)
        groups[group_key].append((normalized, row.get("row_count", 1)))
        source_rows.append((source, scope_key, group_key, normalized))

    canonical = {
        group_key: _preferred_label(values)
        for group_key, values in groups.items()
    }
    return {
        (source, *scope_key): canonical[group_key]
        for source, scope_key, group_key, _normalized in source_rows
    }


def _resolve_label(value, *, mapping, context, normalizer):
    source = clean_reference_text(value)
    if not source:
        return source
    return mapping.get((source, *context), clean_reference_text(normalizer(value)))


class Command(BaseCommand):
    help = (
        "Merge established Cadre, Facility and Institution spelling variants. "
        "Runs as a dry-run unless --apply is supplied."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Persist the reviewed label cleanup.")
        parser.add_argument(
            "--snapshot-id",
            type=int,
            action="append",
            dest="snapshot_ids",
            help="Limit snapshot cleanup to one or more primary-key values.",
        )

    def handle(self, *args, **options):
        self.apply = bool(options["apply"])
        self.summary = defaultdict(int)
        self.master_institution_label_map = {}
        snapshot_ids = options.get("snapshot_ids") or []

        with transaction.atomic():
            self._merge_cadres()
            self._merge_training_institutions()
            self._merge_facilities()
            self._normalize_master_institution_text()
            self._normalize_practicing_records()
            self._normalize_archives()
            self._normalize_snapshots(snapshot_ids)

            changed = sum(self.summary.values())
            if self.apply and changed:
                AuditLog.objects.create(
                    actor=None,
                    action="REFERENCE_LABELS_NORMALIZED",
                    entity_type="ReferenceData",
                    entity_id="cadre-facility-institution",
                    new_values_json=dict(self.summary),
                )

        if self.apply and changed:
            cache.delete("dashboard_reference_breakdown_v4")
            mark_report_data_changed(
                scope="all",
                reason="Reviewed Cadre, Facility and Institution labels normalized",
                source_label="normalize_reference_labels",
            )

        prefix = "Applied" if self.apply else "Dry run"
        if not self.summary:
            self.stdout.write(f"{prefix}: no established label variants required changes.")
            return
        self.stdout.write(self.style.SUCCESS(f"{prefix}: reference-label cleanup plan/results"))
        for key in sorted(self.summary):
            self.stdout.write(f"- {key}: {self.summary[key]}")

    def _record_change(self, key, count=1):
        if count:
            self.summary[key] += int(count)

    def _reassign_foreign_keys(self, source, target, key_prefix):
        """Move every concrete FK to target before deleting source."""
        moved = 0
        for relation in source._meta.related_objects:
            field = relation.field
            if not getattr(field, "many_to_one", False) and not getattr(field, "one_to_one", False):
                continue
            model = relation.related_model
            queryset = model.objects.filter(**{field.name: source})
            count = queryset.count()
            if not count:
                continue
            if self.apply:
                try:
                    queryset.update(**{field.name: target})
                except IntegrityError:
                    for instance in queryset.iterator(chunk_size=500):
                        setattr(instance, field.name, target)
                        instance.save(update_fields=[field.name])
            moved += count
        self._record_change(f"{key_prefix}_foreign_keys_reassigned", moved)
        return moved

    def _merge_cadres(self):
        for source in Cadre.objects.order_by("id"):
            canonical = canonical_cadre_label(source.name)
            if not canonical or canonical == source.name:
                continue
            target = Cadre.objects.filter(name=canonical).exclude(pk=source.pk).first()
            if not target:
                continue
            self._reassign_foreign_keys(source, target, "cadre")
            self._record_change("cadre_master_records_merged")
            if self.apply:
                source.delete()

    @staticmethod
    def _institution_type_compatible(source, target):
        source_type = reference_key(source.type)
        target_type = reference_key(target.type)
        return not source_type or not target_type or source_type == target_type

    def _institution_priority(self, institution, qualification_counts):
        metadata = institution.source_metadata or {}
        official = bool(metadata.get("source_row")) and "medical board" in (institution.regulatory_body_name or "").casefold()
        return (
            1 if official else 0,
            1 if institution.is_active else 0,
            1 if institution.type else 0,
            qualification_counts.get(institution.pk, 0),
            _text_quality(institution.name),
            len(institution.name),
            -institution.pk,
        )

    @staticmethod
    def _institution_scope(institution):
        descriptor = f"{institution.type} {institution.regulatory_body_name}".casefold()
        if "chw" in descriptor or "medical board" in descriptor:
            return "medical"
        if "nurs" in descriptor:
            return "nursing"
        return ""

    def _master_display_name(self, institution):
        return canonical_institution_label(
            institution.name,
            scope=self._institution_scope(institution),
        )

    def _merge_training_institutions(self):
        institutions = list(TrainingInstitution.objects.order_by("id"))
        by_key = defaultdict(list)
        for institution in institutions:
            key = reference_key(institution.name)
            if key and not key.isdigit():
                by_key[key].append(institution)
        qualification_counts = dict(
            Qualification.objects.exclude(institution__isnull=True)
            .values("institution_id")
            .annotate(total=Count("id"))
            .values_list("institution_id", "total")
        )
        source_targets = {}

        # Apply the specifically reviewed spelling aliases first.
        for source in institutions:
            source_key = reference_key(source.name)
            target_key = MASTER_INSTITUTION_ALIASES.get(source_key)
            # Exact-key formatting variants are handled by the duplicate pass
            # below.  Skipping them here prevents a canonical target from ever
            # being pointed back at one of its own aliases.
            if not target_key or source_key == target_key:
                continue
            candidates = [
                candidate for candidate in by_key.get(target_key, [])
                if candidate.pk != source.pk and self._institution_type_compatible(source, candidate)
            ]
            if candidates:
                source_targets[source.pk] = max(
                    candidates,
                    key=lambda item: self._institution_priority(item, qualification_counts),
                )

        # Then merge pure case/punctuation duplicates only when type metadata is
        # consistent.  Numeric/NMS labels and conflicting types stay untouched.
        for _key, duplicates in by_key.items():
            if len(duplicates) < 2:
                continue
            types = {reference_key(item.type) for item in duplicates if item.type}
            if len(types) > 1:
                continue
            target = max(
                duplicates,
                key=lambda item: self._institution_priority(item, qualification_counts),
            )
            for source in duplicates:
                if source.pk != target.pk:
                    source_targets.setdefault(source.pk, target)

        for source_id, target in sorted(source_targets.items()):
            source = TrainingInstitution.objects.filter(pk=source_id).first()
            if not source or source.pk == target.pk:
                continue
            self._reassign_foreign_keys(source, target, "institution")
            display_name = self._master_display_name(target)
            self.master_institution_label_map[reference_key(source.name)] = display_name
            self.master_institution_label_map[reference_key(target.name)] = display_name
            self._record_change("institution_master_records_merged")
            if self.apply:
                metadata = dict(target.source_metadata or {})
                aliases = set(metadata.get("merged_reference_names") or [])
                aliases.add(source.name)
                metadata["merged_reference_names"] = sorted(aliases)
                target.source_metadata = metadata
                target.save(update_fields=["source_metadata"])
                source.delete()

    def _merge_facilities(self):
        facilities = list(Facility.objects.select_related("location").order_by("id"))
        for source in facilities:
            canonical = canonical_facility_label(source.name)
            if not canonical or canonical == source.name:
                continue
            candidates = Facility.objects.filter(
                name=canonical,
                type=source.type,
                ownership=source.ownership,
                location_id=source.location_id,
            ).exclude(pk=source.pk)
            target = candidates.order_by("id").first()
            if target:
                self._reassign_foreign_keys(source, target, "facility")
                self._record_change("facility_master_records_merged")
                if self.apply:
                    source.delete()
            else:
                self._record_change("facility_master_labels_normalized")
                if self.apply:
                    source.name = canonical
                    source.save(update_fields=["name"])

    def _normalize_master_institution_text(self):
        if not self.master_institution_label_map:
            return
        for model, field_name, summary_key in (
            (Qualification, "institution_name", "qualification_institution_text_normalized"),
            (CredentialVerification, "issuing_institution", "credential_institution_text_normalized"),
        ):
            updates = []
            for instance in model.objects.exclude(**{field_name: ""}).iterator(chunk_size=1000):
                source = getattr(instance, field_name)
                canonical = self.master_institution_label_map.get(reference_key(source))
                if canonical and canonical != source:
                    setattr(instance, field_name, canonical)
                    updates.append(instance)
            if updates:
                self._record_change(summary_key, len(updates))
                if self.apply:
                    model.objects.bulk_update(updates, [field_name], batch_size=500)

    def _record_scope(self, record):
        batch = getattr(record, "batch", None)
        return infer_reference_scope(
            target_model=getattr(record, "target_model", ""),
            source_kind=getattr(batch, "source_kind", ""),
        )

    def _record_institution_label(self, record):
        scope = self._record_scope(record)
        label = canonical_institution_label(record.institution_name, scope=scope)
        return self.master_institution_label_map.get(reference_key(label), label)

    def _normalize_practicing_records(self):
        category_rows = (
            PracticingLicenseRecord.objects.exclude(category="")
            .values("category")
            .annotate(row_count=Count("id"))
        )
        category_map = _build_label_map(
            category_rows,
            label_field="category",
            normalizer=lambda row: canonical_cadre_label(row["category"]),
            context=lambda row: (),
        )
        institution_rows = (
            PracticingLicenseRecord.objects.exclude(institution_name="")
            .values("institution_name", "target_model", "batch__source_kind")
            .annotate(row_count=Count("id"))
        )
        institution_map = _build_label_map(
            institution_rows,
            label_field="institution_name",
            normalizer=lambda row: self.master_institution_label_map.get(
                reference_key(canonical_institution_label(
                    row["institution_name"],
                    scope=infer_reference_scope(
                        target_model=row["target_model"],
                        source_kind=row["batch__source_kind"],
                    ),
                )),
                canonical_institution_label(
                    row["institution_name"],
                    scope=infer_reference_scope(
                        target_model=row["target_model"],
                        source_kind=row["batch__source_kind"],
                    ),
                ),
            ),
            context=lambda row: (
                infer_reference_scope(
                    target_model=row["target_model"],
                    source_kind=row["batch__source_kind"],
                ),
            ),
        )
        facility_rows = (
            PracticingLicenseRecord.objects.exclude(workplace_address="")
            .values("workplace_address", "province")
            .annotate(row_count=Count("id"))
        )
        facility_map = _build_label_map(
            facility_rows,
            label_field="workplace_address",
            normalizer=lambda row: canonical_facility_label(row["workplace_address"]),
            context=lambda row: (reference_key(row["province"]),),
        )

        updates = []
        for record in PracticingLicenseRecord.objects.select_related("batch").iterator(chunk_size=1000):
            scope = self._record_scope(record)
            new_category = _resolve_label(
                record.category,
                mapping=category_map,
                context=(),
                normalizer=canonical_cadre_label,
            )
            new_institution = _resolve_label(
                record.institution_name,
                mapping=institution_map,
                context=(scope,),
                normalizer=lambda value: self.master_institution_label_map.get(
                    reference_key(canonical_institution_label(value, scope=scope)),
                    canonical_institution_label(value, scope=scope),
                ),
            )
            new_facility = _resolve_label(
                record.workplace_address,
                mapping=facility_map,
                context=(reference_key(record.province),),
                normalizer=canonical_facility_label,
            )
            if (
                new_category != record.category
                or new_institution != record.institution_name
                or new_facility != record.workplace_address
            ):
                record.category = new_category
                record.institution_name = new_institution
                record.workplace_address = new_facility
                updates.append(record)
        if updates:
            self._record_change("imported_records_labels_normalized", len(updates))
            if self.apply:
                PracticingLicenseRecord.objects.bulk_update(
                    updates,
                    ["category", "institution_name", "workplace_address"],
                    batch_size=500,
                )

    def _normalize_archives(self):
        cadre_rows = (
            RegistryArchiveRecord.objects.exclude(cadre="")
            .values("cadre")
            .annotate(row_count=Count("id"))
        )
        cadre_map = _build_label_map(
            cadre_rows,
            label_field="cadre",
            normalizer=lambda row: canonical_cadre_label(row["cadre"]),
            context=lambda row: (),
        )
        facility_rows = (
            RegistryArchiveRecord.objects.exclude(facility="")
            .values("facility", "province")
            .annotate(row_count=Count("id"))
        )
        facility_map = _build_label_map(
            facility_rows,
            label_field="facility",
            normalizer=lambda row: canonical_facility_label(row["facility"]),
            context=lambda row: (reference_key(row["province"]),),
        )
        updates = []
        for archive in RegistryArchiveRecord.objects.iterator(chunk_size=1000):
            new_cadre = _resolve_label(
                archive.cadre,
                mapping=cadre_map,
                context=(),
                normalizer=canonical_cadre_label,
            )
            new_facility = _resolve_label(
                archive.facility,
                mapping=facility_map,
                context=(reference_key(archive.province),),
                normalizer=canonical_facility_label,
            )
            if new_cadre != archive.cadre or new_facility != archive.facility:
                archive.cadre = new_cadre
                archive.facility = new_facility
                updates.append(archive)
        if updates:
            self._record_change("archived_records_labels_normalized", len(updates))
            if self.apply:
                RegistryArchiveRecord.objects.bulk_update(updates, ["cadre", "facility"], batch_size=500)

    def _normalize_snapshots(self, snapshot_ids):
        snapshots = NursingAnalyticsSnapshot.objects.order_by("id")
        if snapshot_ids:
            snapshots = snapshots.filter(pk__in=snapshot_ids)
        for snapshot in snapshots:
            self._normalize_snapshot_facts(snapshot)
            self._replace_snapshot_metrics(snapshot)
            self._normalize_snapshot_aliases(snapshot)

    def _normalize_snapshot_facts(self, snapshot):
        fact_rows = (
            NursingLifecycleFact.objects.filter(snapshot=snapshot)
            .values("cadre")
            .annotate(row_count=Count("id"))
        )
        cadre_map = _build_label_map(
            fact_rows,
            label_field="cadre",
            normalizer=lambda row: canonical_cadre_label(row["cadre"]),
            context=lambda row: (),
        )
        institution_rows = (
            NursingLifecycleFact.objects.filter(snapshot=snapshot).exclude(institution="")
            .values("institution")
            .annotate(row_count=Count("id"))
        )
        institution_map = _build_label_map(
            institution_rows,
            label_field="institution",
            normalizer=lambda row: self.master_institution_label_map.get(
                reference_key(canonical_institution_label(row["institution"], scope="nursing")),
                canonical_institution_label(row["institution"], scope="nursing"),
            ),
            context=lambda row: (),
        )
        facility_rows = (
            NursingLifecycleFact.objects.filter(snapshot=snapshot).exclude(facility="")
            .values("facility", "province", "organization_type")
            .annotate(row_count=Count("id"))
        )
        facility_map = _build_label_map(
            facility_rows,
            label_field="facility",
            normalizer=lambda row: canonical_facility_label(row["facility"]),
            context=lambda row: (reference_key(row["province"]), reference_key(row["organization_type"])),
        )
        updates = []
        for fact in NursingLifecycleFact.objects.filter(snapshot=snapshot).iterator(chunk_size=1000):
            new_cadre = _resolve_label(
                fact.cadre,
                mapping=cadre_map,
                context=(),
                normalizer=canonical_cadre_label,
            )
            new_institution = _resolve_label(
                fact.institution,
                mapping=institution_map,
                context=(),
                normalizer=lambda value: canonical_institution_label(value, scope="nursing"),
            )
            new_facility = _resolve_label(
                fact.facility,
                mapping=facility_map,
                context=(reference_key(fact.province), reference_key(fact.organization_type)),
                normalizer=canonical_facility_label,
            )
            if new_cadre != fact.cadre or new_institution != fact.institution or new_facility != fact.facility:
                fact.cadre = new_cadre
                fact.institution = new_institution
                fact.facility = new_facility
                updates.append(fact)
        if updates:
            self._record_change("snapshot_lifecycle_facts_normalized", len(updates))
            if self.apply:
                NursingLifecycleFact.objects.bulk_update(updates, ["cadre", "institution", "facility"], batch_size=500)

        # The index is a stored display projection, so keep its latest labels in
        # sync with the facts.  It has no province/organisation context.
        index_updates = []
        for row in NursingPractitionerIndex.objects.filter(snapshot=snapshot).iterator(chunk_size=1000):
            new_cadre = canonical_cadre_label(row.latest_cadre)
            new_facility = canonical_facility_label(row.latest_facility)
            if new_cadre != row.latest_cadre or new_facility != row.latest_facility:
                row.latest_cadre = new_cadre
                row.latest_facility = new_facility
                index_updates.append(row)
        if index_updates:
            self._record_change("snapshot_practitioner_index_labels_normalized", len(index_updates))
            if self.apply:
                NursingPractitionerIndex.objects.bulk_update(
                    index_updates,
                    ["latest_cadre", "latest_facility"],
                    batch_size=500,
                )

    def _replace_snapshot_metrics(self, snapshot):
        self._replace_cadre_metrics(snapshot)
        self._replace_facility_metrics(snapshot)
        self._replace_institution_metrics(snapshot)
        filter_options = dict(snapshot.filter_options or {})
        cadres = list(
            NursingCadreStageMetric.objects.filter(snapshot=snapshot)
            .order_by("cadre")
            .values_list("cadre", flat=True)
        )
        if filter_options.get("cadres") != cadres:
            self._record_change("snapshot_filter_options_normalized")
            if self.apply:
                filter_options["cadres"] = cadres
                snapshot.filter_options = filter_options
                snapshot.save(update_fields=["filter_options"])

    def _replace_cadre_metrics(self, snapshot):
        metrics = list(NursingCadreStageMetric.objects.filter(snapshot=snapshot))
        grouped = {}
        for metric in metrics:
            cadre = canonical_cadre_label(metric.cadre)
            key = (cadre, metric.cadre_group)
            item = grouped.setdefault(key, {
                "provisional": 0,
                "full": 0,
                "atp": 0,
                "total": 0,
                "ids": [],
            })
            item["provisional"] += metric.provisional_licence_count
            item["full"] += metric.full_licence_count
            item["atp"] += metric.authority_to_practice_count
            item["total"] += metric.grand_total
            item["ids"].append(metric.pk)
        changed = len(grouped) != len(metrics) or any(
            key[0] != metric.cadre
            for metric in metrics
            for key in [(canonical_cadre_label(metric.cadre), metric.cadre_group)]
        )
        if not changed:
            return
        self._record_change("snapshot_cadre_metrics_rebuilt", len(metrics))
        if self.apply:
            NursingCadreStageMetric.objects.filter(snapshot=snapshot).delete()
            NursingCadreStageMetric.objects.bulk_create([
                NursingCadreStageMetric(
                    snapshot=snapshot,
                    cadre=cadre,
                    cadre_group=cadre_group,
                    provisional_licence_count=item["provisional"],
                    full_licence_count=item["full"],
                    authority_to_practice_count=item["atp"],
                    grand_total=item["total"],
                    raw_payload={"source_metric_ids": item["ids"], "reference_labels_normalized": True},
                )
                for (cadre, cadre_group), item in grouped.items()
            ], batch_size=500)

    def _replace_facility_metrics(self, snapshot):
        rows = (
            NursingFacilityCadreYearMetric.objects.filter(snapshot=snapshot)
            .values("facility", "province", "organization_type")
            .annotate(row_count=Sum("count"))
        )
        facility_map = _build_label_map(
            rows,
            label_field="facility",
            normalizer=lambda row: canonical_facility_label(row["facility"]),
            context=lambda row: (reference_key(row["province"]), reference_key(row["organization_type"])),
        )
        metrics = list(NursingFacilityCadreYearMetric.objects.filter(snapshot=snapshot))
        grouped = {}
        changed = False
        for metric in metrics:
            facility = _resolve_label(
                metric.facility,
                mapping=facility_map,
                context=(reference_key(metric.province), reference_key(metric.organization_type)),
                normalizer=canonical_facility_label,
            )
            cadre = canonical_cadre_label(metric.cadre)
            key = (facility, metric.province, metric.organization_type, cadre, metric.year, metric.year_label)
            item = grouped.setdefault(key, {"count": 0, "ids": []})
            item["count"] += metric.count
            item["ids"].append(metric.pk)
            changed = changed or facility != metric.facility or cadre != metric.cadre
        changed = changed or len(grouped) != len(metrics)
        if not changed:
            return
        self._record_change("snapshot_facility_metrics_rebuilt", len(metrics))
        if self.apply:
            NursingFacilityCadreYearMetric.objects.filter(snapshot=snapshot).delete()
            NursingFacilityCadreYearMetric.objects.bulk_create([
                NursingFacilityCadreYearMetric(
                    snapshot=snapshot,
                    facility=facility,
                    province=province,
                    organization_type=organization_type,
                    cadre=cadre,
                    year=year,
                    year_label=year_label,
                    count=item["count"],
                    raw_payload={"source_metric_ids": item["ids"], "reference_labels_normalized": True},
                )
                for (facility, province, organization_type, cadre, year, year_label), item in grouped.items()
            ], batch_size=500)

    def _replace_institution_metrics(self, snapshot):
        rows = (
            NursingInstitutionCadreYearMetric.objects.filter(snapshot=snapshot)
            .values("institution")
            .annotate(row_count=Sum("count"))
        )
        institution_map = _build_label_map(
            rows,
            label_field="institution",
            normalizer=lambda row: self.master_institution_label_map.get(
                reference_key(canonical_institution_label(row["institution"], scope="nursing")),
                canonical_institution_label(row["institution"], scope="nursing"),
            ),
            context=lambda row: (),
        )
        metrics = list(NursingInstitutionCadreYearMetric.objects.filter(snapshot=snapshot))
        grouped = {}
        changed = False
        for metric in metrics:
            institution = _resolve_label(
                metric.institution,
                mapping=institution_map,
                context=(),
                normalizer=lambda value: canonical_institution_label(value, scope="nursing"),
            )
            cadre = canonical_cadre_label(metric.cadre)
            key = (institution, metric.lifecycle_stage, cadre, metric.year, metric.year_label)
            item = grouped.setdefault(key, {"count": 0, "ids": []})
            item["count"] += metric.count
            item["ids"].append(metric.pk)
            changed = changed or institution != metric.institution or cadre != metric.cadre
        changed = changed or len(grouped) != len(metrics)
        if not changed:
            return
        self._record_change("snapshot_institution_metrics_rebuilt", len(metrics))
        if self.apply:
            NursingInstitutionCadreYearMetric.objects.filter(snapshot=snapshot).delete()
            NursingInstitutionCadreYearMetric.objects.bulk_create([
                NursingInstitutionCadreYearMetric(
                    snapshot=snapshot,
                    institution=institution,
                    lifecycle_stage=lifecycle_stage,
                    cadre=cadre,
                    year=year,
                    year_label=year_label,
                    count=item["count"],
                    raw_payload={"source_metric_ids": item["ids"], "reference_labels_normalized": True},
                )
                for (institution, lifecycle_stage, cadre, year, year_label), item in grouped.items()
            ], batch_size=500)

    def _normalize_snapshot_aliases(self, snapshot):
        targets = defaultdict(list)
        for institution in TrainingInstitution.objects.order_by("id"):
            targets[reference_key(institution.name)].append(institution)
        updates = []
        for alias in snapshot.institution_aliases.iterator(chunk_size=500):
            canonical = canonical_institution_label(alias.raw_name, scope="nursing")
            candidates = targets.get(reference_key(canonical), [])
            target = candidates[0] if len(candidates) == 1 else None
            if target and alias.verified_institution_id != target.pk:
                alias.verified_institution = target
                alias.status = "verified"
                alias.confidence = 100
                updates.append(alias)
        if updates:
            self._record_change("snapshot_institution_aliases_verified", len(updates))
            if self.apply:
                snapshot.institution_aliases.model.objects.bulk_update(
                    updates,
                    ["verified_institution", "status", "confidence"],
                    batch_size=500,
                )
