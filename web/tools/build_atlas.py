"""Map compiler. See web/README.md for sources and licensing."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from collections import defaultdict
from math import floor
import gzip
import mmap
import struct
import zipfile

import numpy as np
import orjson as json
import shapely as geo

WEB = Path(__file__).resolve().parents[1]
RAW = WEB.parent / "data/cartography/raw"
OUT = WEB / "maps"
SHP = RAW / "land_polygons.shp"
SIZE = 5
# Keep the stroke beyond the clipping edge, even at maximum magnification.
PAD = 0.025


def labels():
    rows = []
    for category, name in enumerate(("10m_geography_marine_polys", "110m_admin_0_countries", "10m_populated_places")):
        features = json.loads((RAW / f"ne_{name}.geojson").read_bytes())["features"]
        for f in features:
            p = {k.lower(): v for k, v in f["properties"].items()}
            en = p.get("name_en") or p["name"]
            zh = p.get("name_zh") or en
            priority = 0
            if category == 0:
                shape = geo.from_geojson(json.dumps(f["geometry"]))
                part = max(geo.get_parts(shape), key=lambda s: s.area)
                point = part.representative_point()
                x, y = point.x, point.y
                zoom = p["min_label"] or 3
            elif category == 1:
                x, y = p["label_x"], p["label_y"]
                zoom = p["min_label"] or 3
            else:
                x, y = f["geometry"]["coordinates"][:2]
                # Density restrictions apply exclusively to cities.
                population = p["pop_max"] or 0
                if p["featurecla"] != "Admin-0 capital" and population < 2_000_000:
                    continue
                zoom = 5 if population >= 5_000_000 else 6 if population >= 1_000_000 else 7
                priority = -population
            if -180 <= x <= 180 and -90 <= y <= 90:
                rows.append([round(x, 4), round(y, 4), zoom, category, zh, en if zh != en else "", priority])
    rows.sort(key=lambda row: (row[3], row[2], row[6]))
    (WEB / "src/map/places.json").write_bytes(json.dumps([r[:6] for r in rows]) + b"\n")
    source = WEB / "node_modules/world-atlas/countries-10m.json"
    (OUT / "countries-10m.json.gz").write_bytes(gzip.compress(source.read_bytes(), 6, mtime=0))


def open_shapes():
    global shapes
    with SHP.open("rb") as f:
        shapes = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)


def cells(low, high, limit):
    return range(max(-limit, floor((low-PAD)/SIZE)), min(limit, floor((high+PAD)/SIZE)+1))


def index():
    buckets = defaultdict(list)
    offset = 100
    # ESRI polygon record headers and extents. No DBF attributes are needed.
    while offset < len(shapes):
        length, = struct.unpack_from(">i", shapes, offset+4)
        offset += 8
        kind, w, s, e, n = struct.unpack_from("<i4d", shapes, offset)
        if kind != 5 or length <= 0:
            raise ValueError(f"Unexpected shape at {offset}")
        for x in cells(w, e, 36):
            for y in cells(s, n, 18):
                buckets[x, y].append(offset)
        offset += length*2
    return sorted(buckets.items(), key=lambda entry: -len(entry[1]))


def polygon(offset):
    rings, count = struct.unpack_from("<ii", shapes, offset+36)
    start = offset+44
    coords = np.frombuffer(shapes, "<f8", count*2, start+rings*4).reshape(-1, 2)
    if rings == 1:
        return geo.Polygon(coords)
    parts = np.frombuffer(shapes, "<i4", rings, start)
    return geo.build_area(geo.MultiLineString(np.split(coords, parts[1:])))


def compile_tile(entry):
    (x, y), offsets = entry
    w, s = x*SIZE, y*SIZE
    items = [polygon(i) for i in offsets]
    items = geo.clip_by_rect(items, w-PAD, s-PAD, w+SIZE+PAD, s+SIZE+PAD)
    items = geo.simplify(items, 0.00035, preserve_topology=False)
    items = items[~geo.is_empty(items)]
    if not len(items):
        return None
    # The source deliberately overlaps adjacent split pieces. Dissolve before
    # drawing so the internal cut lines never appear as shores.
    invalid = ~geo.is_valid(items)
    items[invalid] = geo.buffer(items[invalid], 0)
    merged = geo.union_all(items)
    rings = geo.get_rings(geo.get_parts(merged))
    packed = bytearray()
    for ring in rings:
        points = np.rint(geo.get_coordinates(ring)[:-1]*100000).astype("<i4")
        packed.extend(struct.pack("<i", len(points)))
        packed.extend(points.tobytes())
    key = f"{x}_{y}"
    dest = OUT / "osm" / f"{key}.bin.gz"
    part = dest.with_suffix(".gz.part")
    part.write_bytes(gzip.compress(packed, 4, mtime=0))
    part.replace(dest)
    return key



ARCHIVE = RAW / "land-polygons-split-4326.zip"
MEMBER = "land-polygons-split-4326/land_polygons.shp"


def prepare_source():
    """Download once and only publish a completely extracted, CRC-checked shape."""
    import shutil
    from urllib.request import urlopen

    RAW.mkdir(parents=True, exist_ok=True)
    if not ARCHIVE.exists():
        part = ARCHIVE.with_suffix(".zip.part")
        url = "https://osmdata.openstreetmap.de/download/" + ARCHIVE.name
        with urlopen(url, timeout=30) as response, part.open("wb") as dest:
            total = 0
            while chunk := response.read(1024 * 1024):
                dest.write(chunk)
                total += len(chunk)
                if total % (64 * 1024 * 1024) == 0:
                    print(f"OSM: {total // (1024 * 1024)} MiB", flush=True)
        with zipfile.ZipFile(part) as archive:
            archive.getinfo(MEMBER)
        part.replace(ARCHIVE)

    with zipfile.ZipFile(ARCHIVE) as archive:
        info = archive.getinfo(MEMBER)
        if (SHP.exists() and SHP.stat().st_size == info.file_size
                and SHP.stat().st_mtime_ns >= ARCHIVE.stat().st_mtime_ns):
            return
        part = SHP.with_suffix(".shp.part")
        with archive.open(info) as src, part.open("wb") as dest:
            shutil.copyfileobj(src, dest, 1024 * 1024)
        part.replace(SHP)


def compile_osm():
    prepare_source()
    (OUT / "osm").mkdir(parents=True, exist_ok=True)
    open_shapes()
    jobs = index()
    keys = []
    with ProcessPoolExecutor(5, initializer=open_shapes) as pool:
        for i, key in enumerate(pool.map(compile_tile, jobs)):
            if key:
                keys.append(key)
            if i % 200 == 0:
                print(i, len(jobs), flush=True)
    if not keys:
        raise ValueError("No OSM land tiles generated")
    manifest = OUT / "osm/index.json"
    temp = manifest.with_suffix(".json.part")
    temp.write_bytes(json.dumps(sorted(keys)) + b"\n")
    temp.replace(manifest)
    print(len(keys), "OSM tiles")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--osm-only", action="store_true")
    if not parser.parse_args().osm_only:
        labels()
    compile_osm()
