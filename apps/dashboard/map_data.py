"""Public map data: aggregate records only, never practitioner identities."""
import json
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.db.models import Case, CharField, F, OuterRef, Subquery, Value, When
from django.templatetags.static import static
from django.utils import timezone
from django.urls import reverse

from .models import MappedEntityVerification


FACILITY_TYPES = {"facility", "hospital", "private_clinic"}


def classify_map_queryset(queryset):
    # Legacy imports often typed authority records as facilities/private clinics.
    # Match authority names only, not named hospitals/clinics operated by a PHA.
    return queryset.annotate(map_entity_type=Case(
        When(name__iregex=r"(^|\s)(PHA|Provincial Health Authority)\s*$", then=Value("pha")),
        default=F("entity_type"), output_field=CharField(),
    ))


def build_map_data(queryset):
    latest_note = MappedEntityVerification.objects.filter(entity_id=OuterRef("pk")).order_by("-created_at", "-pk").values("note")[:1]
    records = queryset.annotate(location_note=Subquery(latest_note))
    entities = []
    for entity in records:
        kind = getattr(entity, "map_entity_type", entity.entity_type)
        valid = (entity.has_coordinates and -90 <= entity.latitude <= 90 and -180 <= entity.longitude <= 180)
        approximate = "Approximate offline coordinate" in (entity.location_note or "") or (
            entity.source == "offline_province_centroid" and not entity.google_place_id and entity.verification_status != "verified"
        )
        verified = valid and not approximate and entity.verification_status == "verified"
        query = f"{entity.latitude},{entity.longitude}" if verified else ", ".join(
            part for part in [entity.name, entity.address, entity.district, entity.province, "Papua New Guinea"] if part
        )
        params = {"api": 1, "query": query}
        if entity.google_place_id and not approximate:
            params["query_place_id"] = entity.google_place_id
        detail_url = ''
        if kind in FACILITY_TYPES or kind == 'pha':
            if 'facility' in entity.source_model.lower() and entity.source_object_id.isdigit():
                detail_url = reverse('facility_worker_detail', args=[int(entity.source_object_id)])
            else:
                detail_url = reverse('imported_facility_worker_detail') + '?' + urlencode({'name': entity.name})
        elif 'traininginstitution' in entity.source_model.lower() and entity.source_object_id.isdigit():
            detail_url = reverse('institution_graduand_detail', args=[int(entity.source_object_id)])
        entities.append({
            "id": entity.pk, "name": entity.name,
            "entity_type": dict(entity.ENTITY_TYPE_CHOICES).get(kind, kind), "entity_type_key": kind,
            "office_scope_key": entity.office_scope, "province": entity.province,
            "district": entity.district, "latitude": float(entity.latitude) if valid else None,
            "longitude": float(entity.longitude) if valid else None,
            "location_status": "Verified coordinates" if verified else "Approximate province location" if approximate else "Coordinates awaiting verification" if valid else "Coordinates pending",
            "google_maps_url": "https://www.google.com/maps/search/?" + urlencode(params),
            "detail_url": detail_url,
            "active_workforce_count": entity.active_workforce_count,
            "cadre_summary": entity.cadre_summary,
            "updated_at": entity.updated_at.isoformat(),
        })
    provinces = {}
    for entity in entities:
        key = entity["province"] or "Province not set"
        row = provinces.setdefault(key, {"province": key, "phas": 0, "facilities": 0, "workers": 0, "pha_workers": 0})
        kind = entity["entity_type_key"]
        row["phas"] += kind == "pha"
        row["facilities"] += kind in FACILITY_TYPES
        if kind in FACILITY_TYPES:
            row["workers"] += entity["active_workforce_count"]
        elif kind == "pha":
            row["pha_workers"] += entity["active_workforce_count"]
    tile_root = Path(settings.BASE_DIR) / "static" / "offline_maps"
    manifest = tile_root / "manifest.json"
    tiles = None
    if manifest.is_file() and (tile_root / "tiles/0/0/0.png").is_file():
        try:
            tiles = json.loads(manifest.read_text(encoding="utf-8"))
            tiles["url"] = static("offline_maps/tiles/") + "{z}/{x}/{y}.png"
        except (ValueError, OSError):
            pass
    return {
        "entities": entities,
        "stats": {"records": len(entities), "mapped": sum(e["latitude"] is not None for e in entities),
                  "phas": sum(r["phas"] for r in provinces.values()),
                  "facilities": sum(r["facilities"] for r in provinces.values()),
                  "workers": sum(r["workers"] for r in provinces.values()),
                  "pha_workers": sum(r["pha_workers"] for r in provinces.values())},
        "provinces": sorted(provinces.values(), key=lambda row: row["province"]),
        "tiles": tiles, "refreshed_at": timezone.now().isoformat(),
    }
