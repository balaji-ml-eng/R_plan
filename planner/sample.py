"""Generate a made-up 1 acre survey (KML, DTM, DSM, LAZ) for trying the app."""
from pathlib import Path

import laspy
import numpy as np
import rasterio
from pyproj import CRS, Transformer
from rasterio.transform import from_origin

UTM = CRS.from_epsg(32643)
CORNERS = [(0, 0), (69, 3), (65, 62), (3, 59)]
E0, N0 = 759_000.0, 1_449_000.0


def ground(x, y):
    bump = 0.7 * np.exp(-((x - 45) ** 2 + (y - 42) ** 2) / 220)
    dip = -0.6 * np.exp(-((x - 18) ** 2 + (y - 18) ** 2) / 160)
    return 900 + 0.028 * y + 0.010 * x + bump + dip


def objects(x, y):
    h = np.zeros_like(x)
    h[(x > 10) & (x < 19) & (y > 38) & (y < 46)] = 3.5
    for tx, ty in ((52, 14), (57, 20), (30, 52)):
        r = np.hypot(x - tx, y - ty)
        h = np.maximum(h, np.where(r < 3, 5 * (1 - r / 4), 0))
    return h


def write(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    to_ll = Transformer.from_crs(UTM, 4326, always_xy=True)
    ring = " ".join("%.8f,%.8f,0" % to_ll.transform(E0 + x, N0 + y) for x, y in CORNERS + CORNERS[:1])
    (folder / "boundary.kml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        "<Placemark><name>Sample land</name><Polygon><outerBoundaryIs><LinearRing><coordinates>"
        f"{ring}</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>",
        encoding="utf-8")
    res = 0.5
    xs, ys = np.arange(-5, 75, res) + res / 2, np.arange(68, -5, -res) - res / 2
    X, Y = np.meshgrid(xs, ys)
    for name, z in (("dtm.tif", ground(X, Y)), ("dsm.tif", ground(X, Y) + objects(X, Y))):
        with rasterio.open(folder / name, "w", driver="GTiff", height=z.shape[0], width=z.shape[1], count=1,
                           dtype="float32", crs=UTM.to_wkt(), transform=from_origin(E0 - 5, N0 + 68, res, res),
                           compress="deflate") as ds:
            ds.write(z.astype("float32"), 1)
    rng = np.random.default_rng(7)
    x, y = rng.uniform(-5, 75, 90_000), rng.uniform(-5, 68, 90_000)
    h = objects(x, y)
    z = ground(x, y) + h + rng.normal(0, 0.015, x.size)
    header = laspy.LasHeader(point_format=6, version="1.4")
    header.offsets, header.scales = [E0, N0, 0], [0.001, 0.001, 0.001]
    header.add_crs(UTM)
    las = laspy.LasData(header)
    las.x, las.y, las.z = x + E0, y + N0, z
    las.classification = np.where(h > 0.2, 5, 2).astype(np.uint8)
    las.write(folder / "points.laz")


if __name__ == "__main__":
    write(Path(__file__).resolve().parent.parent / "sample_land")
