"""Install Leaflet and generate PNG XYZ tiles from public-domain Natural Earth.

Run with the project Python. Downloads source data, never bulk-downloads OSM tiles.
"""
import json
import math
from pathlib import Path
from urllib.request import urlopen

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1] / "static"
SOURCE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson"


def download(url):
    with urlopen(url, timeout=90) as response:
        return response.read()


def project(lon, lat, z):
    lat = max(-85.0511, min(85.0511, lat))
    scale = 256 * 2 ** z
    return ((lon + 180) / 360 * scale,
            (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * scale)


def main():
    vendor = ROOT / "vendor/leaflet"
    vendor.mkdir(parents=True, exist_ok=True)
    for name in ["leaflet.js", "leaflet.css", "images/layers.png", "images/layers-2x.png", "images/marker-icon.png", "images/marker-icon-2x.png", "images/marker-shadow.png"]:
        path = vendor / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(download("https://unpkg.com/leaflet@1.9.4/dist/" + name))
    (vendor / "LICENSE").write_bytes(download("https://raw.githubusercontent.com/Leaflet/Leaflet/v1.9.4/LICENSE"))
    features = json.loads(download(SOURCE))["features"]
    count = 0
    # Global overview through z3; PNG and surrounding islands through z8.
    for z in range(9):
        n = 2 ** z
        west, north = project(138, 1, z)
        east, south = project(160, -13, z)
        xs = range(n) if z <= 3 else range(int(west // 256), min(n, int(east // 256) + 1))
        ys = range(n) if z <= 3 else range(int(north // 256), min(n, int(south // 256) + 1))
        polygons = []
        for feature in features:
            geometry = feature["geometry"]
            parts = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
            for part in parts:
                rings = [[project(lon, lat, z) for lon, lat in ring] for ring in part]
                points = rings[0]
                polygons.append((rings, (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points))))
        for x in xs:
            for y in ys:
                tile = Image.new("RGB", (256, 256), "#cde6ef")
                draw = ImageDraw.Draw(tile)
                left, top = x * 256, y * 256
                for rings, (xmin, ymin, xmax, ymax) in polygons:
                    if xmax < left or xmin > left + 256 or ymax < top or ymin > top + 256:
                        continue
                    for index, ring in enumerate(rings):
                        draw.polygon([(px-left, py-top) for px, py in ring], fill="#e6edd8" if index == 0 else "#cde6ef", outline="#92ad96")
                path = ROOT / f"offline_maps/tiles/{z}/{x}/{y}.png"
                path.parent.mkdir(parents=True, exist_ok=True)
                tile.save(path, optimize=True)
                count += 1
        print(f"Installed zoom {z}", flush=True)
    (ROOT / "offline_maps/manifest.json").write_text(json.dumps({
        "minZoom": 0, "maxNativeZoom": 8, "bounds": [[-13, 138], [1, 160]],
        "tile_count": count, "source": SOURCE,
        "attribution": "Natural Earth (public domain)",
        "description": "Regional coastlines and country boundaries; no street-level detail. Global coverage through zoom 3, PNG coverage through zoom 8."
    }, indent=2), encoding="utf-8")
    print(f"Installed {count} raster tiles and Leaflet 1.9.4.")


if __name__ == "__main__":
    main()
