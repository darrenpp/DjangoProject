from urllib.parse import parse_qs, urlparse

from django.test import TestCase
from django.urls import reverse

from .models import MappedEntity, MappedEntityVerification


class LiveMapTests(TestCase):
    def entity(self, name="Hospital", **kwargs):
        values = dict(name=name, normalized_name=name.lower(), entity_type="hospital",
                      office_scope="nursing", province="Central", latitude="-9.4438",
                      longitude="147.1803", active_workforce_count=12, verification_status="verified")
        values.update(kwargs)
        return MappedEntity.objects.create(**values)

    def data(self, **params):
        response = self.client.get(reverse("workforce_map"), {"format": "json", **params})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        return response.json()

    def test_verified_location_links_and_live_update(self):
        entity = self.entity()
        data = self.data()
        self.assertIn("{z}/{x}/{y}.png", data["tiles"]["url"])
        query = parse_qs(urlparse(data["entities"][0]["google_maps_url"]).query)
        self.assertEqual(query["query"], ["-9.443800,147.180300"])
        entity.active_workforce_count = 19
        entity.save()
        self.assertEqual(self.data()["stats"]["workers"], 19)

    def test_seeded_locations_are_not_exact_even_when_source_was_preserved(self):
        entity = self.entity(source="legacy import")
        MappedEntityVerification.objects.create(entity=entity, new_status="pending", note="Approximate offline coordinate seeded from PNG province centroid: central")
        record = self.data()["entities"][0]
        self.assertEqual(record["location_status"], "Approximate province location")
        self.assertIn("Hospital", parse_qs(urlparse(record["google_maps_url"]).query)["query"][0])

    def test_filters_and_separate_pha_counts(self):
        self.entity()
        self.entity("Central PHA", entity_type="pha", active_workforce_count=50)
        self.entity("Medical", office_scope="medical", active_workforce_count=99)
        self.entity("Inactive", is_active=False)
        self.entity("School", entity_type="school", active_workforce_count=100)
        data = self.data(office="nursing")
        self.assertEqual(data["stats"]["facilities"], 1)
        self.assertEqual(data["stats"]["phas"], 1)
        self.assertEqual(data["stats"]["workers"], 12)
        self.assertEqual(data["stats"]["pha_workers"], 50)
        self.assertEqual(self.data(province="Missing")["entities"], [])

    def test_missing_and_invalid_coordinates_do_not_create_markers(self):
        self.entity(latitude=None, longitude=None, active_workforce_count=0)
        self.entity("Invalid", latitude="91")
        data = self.data()
        self.assertEqual(data["stats"]["mapped"], 0)
        self.assertEqual(data["entities"][0]["active_workforce_count"], 0)

    def test_legacy_pha_names_are_included_without_reclassifying_pharmacies_or_hospitals(self):
        self.entity("Central Provincial Health Authority", entity_type="facility")
        self.entity("Enga PHA", entity_type="private_clinic")
        self.entity("City Pharmacy", entity_type="private_clinic")
        self.entity("Central Provincial Health Authority - District Hospital")
        data = self.data(type="pha")
        self.assertEqual(data["stats"]["phas"], 2)
        self.assertEqual(data["stats"]["facilities"], 0)
        self.assertEqual(self.data()["stats"]["facilities"], 2)

    def test_script_content_is_safely_serialized(self):
        self.entity('</script><script>alert(1)</script>')
        response = self.client.get(reverse("workforce_map"))
        self.assertNotContains(response, '</script><script>alert(1)</script>')
        self.assertContains(response, r'\u003C/script\u003E')

    def test_all_records_are_included_beyond_old_limit(self):
        MappedEntity.objects.bulk_create([
            MappedEntity(name=f"Facility {i}", normalized_name=f"facility {i}", entity_type="facility")
            for i in range(601)
        ])
        self.assertEqual(self.data()["stats"]["records"], 601)
