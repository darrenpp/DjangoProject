# Facility map assets

Installed: 342 PNG XYZ tiles, generated from Natural Earth 1:50m country polygons.
Global coverage at zooms 0–3; PNG region (138–160 E, 13 S–1 N) at zooms 4–8.
These are regional coastlines and country boundaries, not street or satellite imagery.

The map uses OpenStreetMap streets online and falls back to local tiles on errors.
Select Offline regional map in the layer menu for immediate offline use.
Leaflet 1.9.4 is vendored in static/vendor/leaflet, including its license.
The pack is automatically detected; no environment flag or Google API key is needed.

Regenerate from the project root:
    .venv/Scripts/python.exe tools/install_offline_map.py

The installer renders public-domain geographic data locally; it does not bulk-download
OpenStreetMap tiles. Sources and terms:
https://www.naturalearthdata.com/about/terms-of-use/
https://operations.osmfoundation.org/policies/tiles/

Deployments serving collected assets must run manage.py collectstatic --noinput.
Offline use still requires access to the platform server. Google Maps needs internet.

Records refresh every 30 seconds using ?format=json with the current filters.
Workers are stored MappedEntity.active_workforce_count and cadre_summary values,
not live attendance. PHA and facility totals are separate because coverage may overlap.
Province grouping does not establish facility-to-PHA ownership.

Verified, non-approximate coordinates generate coordinate-based Google Maps links.
Seeded province coordinates and unverified records open a name/address search.
Staff must verify facility coordinates before they can be represented as exact.
