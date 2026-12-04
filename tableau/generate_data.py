"""Build the local market dataset and world map from public, documented sources."""

import csv
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from urllib.request import Request, urlopen
from zipfile import ZipFile

from pyproj import Transformer
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parent.parent
GRAPHS = "https://ourworldindata.org/grapher/"
NATURAL_EARTH = "https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_admin_0_countries_ind.zip"
SERIES = {
    "electric_sales": ("electric-car-sales.csv", int),
    "electric_share": ("electric-car-sales-share.csv", lambda value: float(value) / 100),
    "electric_stock": ("electric-car-stocks.csv", int),
    "battery_share": ("bev-share-new-ev.csv", lambda value: float(value) / 100),
}


def fetch(url):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36"}
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        return response.read()


def markets(sources):
    merged = {}
    for (metric, (_, convert)), source in zip(SERIES.items(), sources):
        table = csv.reader(source.decode("utf-8-sig").splitlines())
        entity, code, year, _ = next(table)
        assert (entity, code, year) == ("Entity", "Code", "Year")

        for entity, code, year, value in table:
            if (len(code) != 3 and code not in ("OWID_WRL", "OWID_KOS")) or not value:
                continue
            record = merged.setdefault((code, int(year)), {"country": entity, "code": code, "year": int(year)})
            record[metric] = convert(value)

    rows = sorted(merged.values(), key=lambda row: (row["year"], row["country"]))
    latest = max(row["year"] for row in rows if row["code"] == "OWID_WRL" and "electric_sales" in row)
    latest_world = merged["OWID_WRL", latest]
    latest_india = merged["IND", latest]
    assert latest_world["electric_sales"] > 10_000_000 and latest_india["electric_sales"] > 0
    assert all(0 <= row[key] <= 1 for row in rows for key in ("electric_share", "battery_share") if key in row)
    return rows


def shape_reader():
    try:
        import shapefile
    except ImportError:
        # PyShp is pure Python and can be loaded from a temporary directory.
        with TemporaryDirectory(prefix="ev-atlas-shapes-") as folder:
            target = Path(folder).resolve()
            assert target.parent == Path(gettempdir()).resolve()
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                            "--target", str(target), "pyshp>=2.3,<3"], check=True)
            sys.path.insert(0, str(target))
            import shapefile
            sys.path.remove(str(target))
    return shapefile.Reader


def geometry_polygons(geometry):
    if geometry.geom_type == "Polygon":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from geometry_polygons(part)


def make_map(zipped_map, records):
    labels = {row["code"]: row["country"] for row in records}
    project = Transformer.from_crs("EPSG:4326", "+proj=eqearth", always_xy=True)
    width_half = project.transform(180, 0)[0]
    north = project.transform(0, 90)[1]
    scale = 495 / width_half
    height = round(2 * north * scale + 10)

    def coordinates(ring):
        for longitude, latitude in ring.coords:
            x, y = project.transform(longitude, latitude)
            yield round(500 + x * scale, 2), round(height / 2 - y * scale, 2)

    def make_path(ring):
        return "M" + "L".join(f"{x:g},{y:g}" for x, y in coordinates(ring)) + "Z"

    reader = shape_reader()
    with ZipFile(BytesIO(zipped_map)) as archive:
        parts = {ext: BytesIO(archive.read(next(name for name in archive.namelist() if name.endswith("." + ext))))
                 for ext in ("shp", "shx", "dbf")}
        with reader(**parts, encoding="utf-8") as world:
            countries = list(world.iterShapeRecords())

    paths = []
    native_polygons = []
    seen = set()

    for entry in countries:
        row = entry.record.as_dict()
        candidates = (row["ISO_A3"], row.get("ISO_A3_EH"), row["ADM0_A3"], row.get("WB_A3"))
        if row["ADM0_A3"] == "KOS":
            code = "OWID_KOS"
        else:
            code = next((candidate for candidate in candidates if candidate in labels), row["ADM0_A3"])
        if code == "-99":
            code = "NE_" + str(row["NE_ID"])
        seen.add(code)
        geography = shape(entry.shape.__geo_interface__)
        simplified = geography.simplify(0.22, preserve_topology=True)
        country = labels.get(code, row["NAME_LONG"])
        path = []
        for index, polygon in enumerate(geometry_polygons(simplified)):
            outline = tuple(coordinates(polygon.exterior))
            if len(set(outline)) < 3:
                continue
            path.append(make_path(polygon.exterior))
            path.extend(make_path(ring) for ring in polygon.interiors)
            native_polygons.append((country, code, f'{row["NE_ID"]}-{index}', outline))
        if path:
            paths.append({"code": code, "name": country, "path": "".join(path)})

    missing = sorted(set(labels) - seen - {"OWID_WRL"})
    assert not {"IND", "CHN", "USA", "FRA", "NOR"} & set(missing), missing
    assert len(paths) >= 230 and any(path["code"] == "IND" for path in paths)
    print(f"Projected {len(paths)} Natural Earth India-perspective features. Markets without a match: {missing}")
    return {"width": 1000, "height": height, "countries": paths}, native_polygons


def write_map_table(path, polygons, rows):
    by_key = {(row["code"], row["year"]): row for row in rows}
    years = sorted({row["year"] for row in rows if "electric_sales" in row and row["code"] == "OWID_WRL"})
    fields = ("country", "code", "year", "polygon", "point", "map_x", "map_y", "electric_share")
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(fields)
        for year in years:
            for country, code, polygon_id, coords in polygons:
                metric = by_key.get((code, year), {}).get("electric_share", "")
                writer.writerows((country, code, year, polygon_id, index, x, -y, metric)
                                 for index, (x, y) in enumerate(coords))


def main():
    urls = [GRAPHS + filename for filename, _ in SERIES.values()] + [NATURAL_EARTH]
    with ThreadPoolExecutor() as pool:
        *market_files, map_file = pool.map(fetch, urls)
    rows = markets(market_files)
    projected_map, polygons = make_map(map_file, rows)

    dataset = ROOT / "data" / "ev_market.csv"
    with dataset.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=("country", "code", "year", *SERIES))
        writer.writeheader()
        writer.writerows(rows)
    map_path = ROOT / "static" / "world-map.json"
    map_path.write_text(json.dumps(projected_map, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    write_map_table(ROOT / "data" / "world_map.csv", polygons, rows)
    latest_world = next(row for row in reversed(rows) if row["code"] == "OWID_WRL")
    print(f"Wrote {len(rows)} observed market-year rows. Latest world record: {latest_world}.")


if __name__ == "__main__":
    main()
