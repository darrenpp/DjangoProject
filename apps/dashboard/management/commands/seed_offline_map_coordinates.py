import hashlib
from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.dashboard.models import MappedEntity, MappedEntityVerification


PNG_PROVINCE_CENTROIDS = {
    "autonomous region of bougainville": (-6.2297, 155.5650),
    "bougainville": (-6.2297, 155.5650),
    "central province": (-9.1366, 147.4627),
    "chimbu province": (-6.3097, 144.8731),
    "simbu province": (-6.3097, 144.8731),
    "east new britain province": (-4.3893, 152.0282),
    "east sepik province": (-4.1470, 143.0078),
    "eastern highlands province": (-6.5862, 145.6689),
    "enga province": (-5.4560, 143.5636),
    "gulf province": (-7.7828, 145.7706),
    "hela province": (-5.8829, 142.8700),
    "jiwaka province": (-5.8697, 144.6978),
    "madang province": (-5.2248, 145.7856),
    "manus province": (-2.0941, 146.8761),
    "milne bay province": (-10.3157, 150.4588),
    "morobe province": (-6.8014, 146.5616),
    "national capital district": (-9.4438, 147.1803),
    "new ireland province": (-3.3125, 151.5770),
    "oro province": (-8.8988, 148.1893),
    "northern province": (-8.8988, 148.1893),
    "southern highlands province": (-6.2867, 143.9555),
    "west new britain province": (-5.7047, 150.0259),
    "west sepik province": (-3.8280, 141.7540),
    "sandaun province": (-3.8280, 141.7540),
    "western highlands province": (-5.8575, 144.2304),
    "western province": (-7.0697, 141.5333),
}


def normalize(value):
    return " ".join(str(value or "").strip().lower().split())


def province_key(entity):
    value = normalize(entity.province)
    if value in PNG_PROVINCE_CENTROIDS:
        return value
    for key in PNG_PROVINCE_CENTROIDS:
        if key in value or value in key:
            return key
    text = normalize(" ".join([entity.name, entity.address, entity.district]))
    for key in PNG_PROVINCE_CENTROIDS:
        if key in text:
            return key
    return ""


def deterministic_offset(entity):
    digest = hashlib.sha256(f"{entity.pk}:{entity.normalized_name}".encode("utf-8")).digest()
    lat_offset = ((digest[0] / 255) - 0.5) * 0.36
    lng_offset = ((digest[1] / 255) - 0.5) * 0.36
    return lat_offset, lng_offset


class Command(BaseCommand):
    help = "Populate approximate offline coordinates for mapped PNG entities using local province centroids."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=500, help="Maximum records to update.")
        parser.add_argument("--office", choices=["all", "nursing", "medical", "shared"], default="all")
        parser.add_argument("--type", dest="entity_type", default="all")
        parser.add_argument("--force", action="store_true", help="Replace existing coordinates too.")
        parser.add_argument("--dry-run", action="store_true", help="Show what would be updated without saving.")

    def handle(self, *args, **options):
        queryset = MappedEntity.objects.filter(is_active=True).order_by("name")
        if not options["force"]:
            queryset = queryset.filter(latitude__isnull=True, longitude__isnull=True)
        if options["office"] != "all":
            queryset = queryset.filter(office_scope=options["office"])
        if options["entity_type"] != "all":
            queryset = queryset.filter(entity_type=options["entity_type"])

        updated = skipped = 0
        limit = max(options["limit"], 0)
        for entity in queryset[:limit]:
            key = province_key(entity)
            if not key:
                skipped += 1
                continue
            lat, lng = PNG_PROVINCE_CENTROIDS[key]
            lat_offset, lng_offset = deterministic_offset(entity)
            new_lat = Decimal(str(round(lat + lat_offset, 6)))
            new_lng = Decimal(str(round(lng + lng_offset, 6)))
            if options["dry_run"]:
                self.stdout.write(f"{entity.pk}: {entity.name} -> {new_lat}, {new_lng} ({key})")
                updated += 1
                continue
            previous_status = entity.verification_status
            entity.latitude = new_lat
            entity.longitude = new_lng
            entity.source = entity.source or "offline_province_centroid"
            if entity.verification_status == "unverified":
                entity.verification_status = "pending"
            entity.save(update_fields=["latitude", "longitude", "source", "verification_status", "updated_at"])
            MappedEntityVerification.objects.create(
                entity=entity,
                previous_status=previous_status,
                new_status=entity.verification_status,
                note=f"Approximate offline coordinate seeded from PNG province centroid: {key}. Verify before official use.",
            )
            updated += 1

        self.stdout.write(self.style.SUCCESS(f"Offline coordinate seeding complete: updated={updated}, skipped={skipped}"))
