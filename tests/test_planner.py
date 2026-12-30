import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import laspy
import rasterio
from rasterio.transform import from_origin

from planner import assistant, files, grading, layout, project, ramps, sample, services, store, surroundings, underground, vastu  # noqa: E402

SHAPES = {
    "rectangle 1 acre": [(0, 0), (67, 0), (67, 60.4), (0, 60.4)],
    "narrow": [(0, 0), (35, 0), (35, 115), (0, 115)],
    "L shape": [(0, 0), (90, 0), (90, 45), (45, 45), (45, 90), (0, 90)],
    "irregular": [(0, 0), (80, 12), (96, 61), (48, 88), (7, 54)],
    "tilted": [(0, 30), (60, 0), (90, 60), (30, 90)],
    "12 acres": [(0, 0), (240, 0), (230, 210), (10, 200)],
}


class LayoutTests(unittest.TestCase):
    def test_every_shape_gets_valid_layouts(self):
        for name, pts in SHAPES.items():
            with self.subTest(name):
                land = Polygon(pts)
                options = layout.design_layouts(land, LineString(pts[:2]), project.DEFAULTS)
                self.assertTrue(options, "no layout")
                for o in options:
                    self.assertTrue(o["passed"], o["checks"])
                    # No road may be thinner than the chosen width (slanted mouths excepted).
                    core = o["roads"].buffer(-4.3, join_style=2).buffer(4.3, join_style=2)
                    self.assertLessEqual(o["roads"].difference(core).area, 0.03 * o["roads"].area)
                    for i, p in enumerate(o["plots"]):
                        self.assertTrue(land.buffer(0.1).contains(p))
                        self.assertLess(p.intersection(o["park"]).area, 0.5)
                        self.assertTrue(all(p.intersection(q).area < 0.5 for q in o["plots"][i + 1:]))
                    self.assertAlmostEqual(sum(a["pct"] for a in o["areas"]), 100, delta=1)
                print(f"  {name}: {[o['count'] for o in options]} plots")


class SurveyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        sample.write(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_levelling_balances_soil_and_laz_matches_dtm(self):
        kml = self.dir / "boundary.kml"
        a = project.load_site("a", kml, dtm=self.dir / "dtm.tif", dsm=self.dir / "dsm.tif")
        b = project.load_site("b", kml, laz=self.dir / "points.laz")
        self.assertAlmostEqual(a.polygon.area, 3900, delta=200)
        self.assertLess(abs(a.ground[a.inside] - b.ground[b.inside]).mean(), 0.05)
        # A point cloud without a coordinate system needs its EPSG code when it is not in UTM.
        import laspy
        from pyproj import Transformer
        cloud = laspy.read(self.dir / "points.laz")
        to = Transformer.from_crs(cloud.header.parse_crs(), 3857, always_xy=True)
        x, y = to.transform(np.asarray(cloud.x), np.asarray(cloud.y))
        bare = laspy.LasData(laspy.LasHeader(point_format=0, version="1.2"))
        bare.header.offsets, bare.header.scales = [x.min(), y.min(), 0], [0.01, 0.01, 0.01]
        bare.x, bare.y, bare.z, bare.classification = x, y, cloud.z, cloud.classification
        bare.write(self.dir / "bare.las")
        with self.assertRaisesRegex(files.InputError, "EPSG"):
            project.load_site("c", kml, laz=self.dir / "bare.las")
        c = project.load_site("c", kml, laz=self.dir / "bare.las", epsg=3857)
        self.assertLess(abs(c.ground[c.inside] - b.ground[b.inside]).mean(), 0.2)

        e = project.plan(a, {"level_choice": "balanced"})["earthwork"]
        self.assertLess(e["spare_m3"] + e["buy_m3"], 5)
        self.assertLessEqual(e["max_depth_m"], 2.0)
        self.assertGreater(e["cut_m3"], 0)

        # A level fixed from the road keeps every part of the land above it, at the cost of soil.
        road = e["road_level_m"] + 0.6
        high = project.plan(a, {"road_level": road, "flood_level": road})["earthwork"]
        levels = project.plan(a, {"road_level": road, "flood_level": road})["_levels"]
        design = levels[0]
        self.assertGreaterEqual(design[a.inside].min(), road + grading.FREEBOARD - 0.01)
        self.assertTrue(high["safe"] and high["buy_m3"] > 0)
        self.assertEqual([c["id"] for c in high["choices"]], ["road", "balanced", "low_side"])
        self.assertFalse(next(c for c in high["choices"] if c["id"] == "balanced")["safe"])
        self.assertAlmostEqual(high["topsoil_m3"], 0.15 * a.polygon.area, delta=0.05 * a.polygon.area)

        sheet = project.export_levels(a, levels, 5).strip().splitlines()
        self.assertGreater(len(sheet), 100)
        cells = sheet[1].split(",")
        self.assertAlmostEqual(float(cells[5]) - float(cells[4]), float(cells[7]) - float(cells[6]), places=2)
        self.assertLessEqual(grading._drain(4000, 50, 0.5)["width_m"], grading._drain(40000, 80, 0.5)["width_m"])

        # Services sit on the site, clear of plots and roads, and go into the drawing.
        result = project.plan(a, {})
        option, raw = result["options"][0], result["_raw"][0]
        s = raw["services"]
        self.assertTrue(option["services"]["poles"] and s["gates"] and s["wall"])
        plots = [p for _, p in raw["numbered"]]
        for u in s["utilities"]:
            self.assertTrue(a.polygon.buffer(0.1).contains(u["shape"]), u["name"])
            self.assertLess(u["shape"].intersection(raw["roads"]).area, 0.1, u["name"])
            self.assertTrue(all(u["shape"].intersection(p).area < 0.1 for p in plots), u["name"])
        dxf = self.dir / "out.dxf"
        project.export_dxf(a, raw, dxf)
        self.assertIn("STREET_LIGHT", dxf.read_text())

        # Removing one plot and turning another into park keeps the other numbers.
        before = project.plan(a, {})["options"][0]
        edits = [{"option": before["label"], "no": 1, "to": "empty"}, {"option": before["label"], "no": 2, "to": "park"}]
        after = project.plan(a, {"edits": edits})["options"][0]
        self.assertEqual(after["count"], before["count"] - 2)
        self.assertEqual({p["no"] for p in after["plots"]}, {p["no"] for p in before["plots"]} - {1, 2})
        self.assertGreater(after["areas"][2]["sqm"], before["areas"][2]["sqm"])


class CommandTests(unittest.TestCase):
    def test_common_commands_need_no_model(self):
        context = {"plot_numbers": [1, 2, 5, 6]}
        cases = {
            "remove plot 5": [{"type": "plot", "no": 5, "to": "empty"}],
            "make plots 1 and 2 a park": [{"type": "plot", "no": 1, "to": "park"}, {"type": "plot", "no": 2, "to": "park"}],
            "restore plot 6": [{"type": "plot", "no": 6, "to": "plot"}],
            "make roads 12 m": [{"type": "set", "key": "road_width", "value": 12.0}],
            "could you put a club house where plot 5 is": [{"type": "plot", "no": 5, "to": "amenity"}],
            "add a house on plot 6": [{"type": "plot", "no": 6, "to": "plot"}],
            "remove the house on plot 2": [{"type": "plot", "no": 2, "to": "empty"}],
            "use 30x50 plots": [{"type": "set", "key": "plot_size", "value": "30x50"}],
            "park 15%": [{"type": "set", "key": "park_pct", "value": 15.0}],
            "hide houses": [{"type": "layer", "key": "houses", "value": False}],
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(assistant.check(assistant.rules(text, context), context)[0], expected)
        self.assertEqual(assistant.check(assistant.rules("remove plot 40", context), context)[0], [])


    def test_leftover_land_is_sold(self):
        land = Polygon([(0, 0), (100, 0), (100, 40), (50, 40), (50, 90), (0, 90)])
        road = LineString(land.exterior.coords[:2])
        plain = layout.design_layouts(land, road, {**project.DEFAULTS, "fill_leftover": False})[0]
        filled = layout.design_layouts(land, road, dict(project.DEFAULTS))[0]
        self.assertGreater(filled["saleable_sqm"], plain["saleable_sqm"])
        self.assertTrue(filled["passed"])
        for n, p in enumerate(filled["plots"]):
            self.assertTrue(p.buffer(0.1).contains(filled["cores"][p.wkb]))
            self.assertTrue(all(p.intersection(q).area < 0.5 for q in filled["plots"][n + 1:]))

    def test_small_land_sells_along_the_public_road(self):
        land = Polygon([(0, 0), (32, 0), (32, 25), (0, 25)])
        road = LineString(land.exterior.coords[:2])
        best = layout.design_layouts(land, road, dict(project.DEFAULTS))[0]
        self.assertTrue(best["passed"], best["checks"])
        self.assertTrue(best["roads"].is_empty)
        self.assertGreaterEqual(best["count"], 3)
        self.assertGreaterEqual(best["saleable_sqm"], 0.6 * land.area)
        self.assertGreaterEqual(best["park"].area, 0.1 * land.area - 0.5)
        for i, p in enumerate(best["plots"]):
            self.assertLess(p.distance(road), project.DEFAULTS["edge_gap"] + 0.1)
            self.assertTrue(all(p.intersection(q).area < 0.5 for q in best["plots"][i + 1:]))

    def test_sizes_are_mixed(self):
        land = Polygon([(0, 0), (100, 0), (100, 90), (0, 90)])
        road = LineString(land.exterior.coords[:2])
        # Two sizes of one depth, and a third that needs deeper blocks.
        for chosen in ("30x40,40x40", "30x40,30x50,20x30"):
            with self.subTest(chosen):
                options = layout.design_layouts(land, road, {**project.DEFAULTS, "plot_size": chosen})
                self.assertTrue(options)
                for o in options:
                    self.assertTrue(o["passed"], o["checks"])
                    for i, p in enumerate(o["plots"]):
                        self.assertTrue(all(p.intersection(q).area < 0.5 for q in o["plots"][i + 1:]))
                # Land to sell comes first in the other choices; one of them must still hold every size.
                self.assertTrue(any(all(m["count"] > 0 for m in o["mix"]) for o in options), [o["mix"] for o in options])
                print(f"  {chosen}: {[m['count'] for m in options[0]['mix']]}")
        self.assertEqual(layout.plot_sizes("30x40,banana"), [])

    def test_vastu(self):
        land = Polygon([(0, 0), (90, 0), (90, 80), (0, 80)])
        road = LineString(land.exterior.coords[:2])
        settings = {**project.DEFAULTS, "vastu": True}
        option = layout.design_layouts(land, road, settings)[0]
        self.assertEqual(option["label"], "Best Vastu")
        self.assertTrue(option["passed"])
        self.assertGreaterEqual(vastu.park_share(land, option["park"]), 0.3)
        option["numbered"] = list(enumerate(option["plots"], 1))
        option["gap"] = settings["edge_gap"]
        option["services"] = services.design(land, road, option, vastu=True)
        result = vastu.assess(land, road, option)
        self.assertGreater(result["facing"]["East"] + result["facing"]["North"], result["facing"]["South"])
        sump = next(u for u in option["services"]["utilities"] if u["kind"] == "sump")
        self.assertGreater(sump["x"] + sump["y"], land.centroid.x + land.centroid.y)

    def test_sewer_falls_by_gravity(self):
        land = Polygon([(0, 0), (100, 0), (100, 90), (0, 90)])
        road = LineString(land.exterior.coords[:2])
        option = layout.design_layouts(land, road, dict(project.DEFAULTS))[0]
        option["numbered"] = list(enumerate(option["plots"], 1))
        option["gap"] = project.DEFAULTS["edge_gap"]
        # Ground rising away from the road by 1 in 100.
        net = services.design(land, road, option, level=lambda x, y: 100 + y / 100)["underground"]
        self.assertTrue(net["manholes"])
        for ax, ay, da, bx, by, db in net["pipes"]:
            run = math.dist((ax, ay), (bx, by))
            self.assertLessEqual(run, underground.SPACING + 0.1)
            fall = (100 + ay / 100 - da) - (100 + by / 100 - db)
            self.assertGreaterEqual(fall, run / underground.FALL - 0.03)
            self.assertGreaterEqual(da, underground.COVER - 0.02)

    def test_sewer_reaches_every_road(self):
        roads = [LineString([(10, 0), (10, 60)]), LineString([(50, 0), (50, 60)])]
        net = underground.sewer(roads, Point(10, 0), lambda x, y: 100.0)
        for x in (10, 50):
            self.assertTrue(any(m["x"] == x and m["y"] == 60 for m in net["manholes"]))
        self.assertGreater(net["length"], 150)

    def test_saved_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            survey = Path(tmp) / "boundary.kml"
            survey.write_text("<kml/>", encoding="utf-8")
            kept, store.ROOT = store.ROOT, Path(tmp) / "projects"
            try:
                source = {"files": {"boundary": survey}, "epsg": None, "sample": False}
                pid = store.save(None, "North field", source, {"summary": {"plots": 9, "sold": 0, "booked": 0}})
                survey.unlink()
                store.save(pid, "North field", source, {"summary": {"plots": 9, "sold": 2, "booked": 1}})
                self.assertTrue(store.files_of(pid)["boundary"].is_file())
                self.assertEqual([(p["name"], p["sold"]) for p in store.listing()], [("North field", 2)])
                with self.assertRaises(files.InputError):
                    store.read("../../etc")
                store.delete(pid)
                self.assertEqual(store.listing(), [])
            finally:
                store.ROOT = kept

    def test_saved_layout_stays_the_same(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        folder = Path(made.name)
        sample.write(folder)
        with tempfile.TemporaryDirectory() as tmp:
            files_of = {"boundary": folder / "boundary.kml", "dtm": folder / "dtm.tif"}
            site = project.load_site("Land", **files_of)
            first = project.plan(site, {"plot_size": "30x40,30x50"})
            kept, store.ROOT = store.ROOT, Path(tmp) / "projects"
            try:
                frozen = project.frozen_layout(site, first["settings"])
                pid = store.save(None, "Land", {"files": files_of, "epsg": None, "sample": True}, {}, frozen)
                again = project.load_site("Land", **store.files_of(pid))
                project.restore_layout(again, store.read(pid)["layout"])
            finally:
                store.ROOT = kept

            def forbidden(*_):
                raise AssertionError("a saved layout was drawn again")

            planner, layout.design_layouts = layout.design_layouts, forbidden
            try:
                # Changing how the ground is levelled must not move any plot either.
                second = project.plan(again, {**first["settings"], "slope_pct": 1.0})
            finally:
                layout.design_layouts = planner
            for a, b in zip(first["options"], second["options"]):
                self.assertEqual([(p["no"], p["rings"], p["core"]) for p in a["plots"]],
                                 [(p["no"], p["rings"], p["core"]) for p in b["plots"]])
                self.assertEqual(a["mix"], b["mix"])

    def test_ramps_are_gentle(self):
        land = Polygon([(0, 0), (40, 0), (40, 60), (0, 60)])
        grid = files.Grid(land)
        inside = shapely.contains_xy(land, grid.X, grid.Y)
        # A one metre step across a road, one metre above the public road.
        design = np.where(grid.Y < 30, 101.0, 102.0)
        roads = Polygon([(15, 0), (24, 0), (24, 60), (15, 60)])
        surface, found = ramps.build(grid, design, inside, roads, LineString([(0, 0), (40, 0)]), 0.0, 100.0)
        road = inside & shapely.contains_xy(roads, grid.X, grid.Y)
        for axis in (0, 1):
            step = np.abs(np.diff(surface, axis=axis))
            both = road[1:, :] & road[:-1, :] if axis == 0 else road[:, 1:] & road[:, :-1]
            self.assertLessEqual(float(step[both].max()), ramps.GRADE * grid.cell + 1e-6)
        self.assertLess(float(surface[road & (grid.Y < 1)].max()), 100.2)
        self.assertTrue(any(r["entrance"] for r in found["list"]))
        self.assertTrue(np.allclose(surface[~road], design[~road]))

    def test_neighbouring_land(self):
        # Ground rising to the east: rain comes in from that side until our land stands above it.
        X, Y = np.meshgrid(np.arange(-60, 101.0, 2), np.arange(-60, 101.0, 2))
        inside = (X >= 0) & (X <= 40) & (Y >= 0) & (Y <= 40)
        around = surroundings.Around(2.0, X, Y, 100 + 0.02 * X, inside)
        flat = surroundings.inflow(around, around.ground)
        self.assertGreater(flat["area_sqm"], 1500)
        self.assertGreater(np.median(flat["x"]), 30)
        raised = surroundings.inflow(around, np.where(inside, 110.0, around.ground))
        self.assertEqual(raised["area_sqm"], 0)

    def test_photo_and_neighbourhood(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            sample.write(d)
            # A wider terrain and photo, with a flat-roofed block beside the land.
            x0, y0 = sample.E0 - 60, sample.N0 + 130
            z = np.full((380, 380), 900.0, dtype="float32")
            top = z.copy()
            top[260:280, 10:40] += 4.0
            photo = np.full((3, 380, 380), 170, dtype="uint8")
            common = dict(driver="GTiff", height=380, width=380, crs=sample.UTM.to_wkt(), transform=from_origin(x0, y0, 0.5, 0.5))
            for name, data in (("dtm.tif", z), ("dsm.tif", top)):
                with rasterio.open(d / name, "w", count=1, dtype="float32", **common) as out:
                    out.write(data, 1)
            with rasterio.open(d / "ortho.tif", "w", count=3, dtype="uint8", **common) as out:
                out.write(photo)
            site = project.load_site("s", d / "boundary.kml", dtm=d / "dtm.tif", dsm=d / "dsm.tif", ortho=d / "ortho.tif")
        view = project.describe(site)["around"]
        self.assertTrue(view["photo"]["url"].startswith("data:image/jpeg"))
        self.assertEqual(len(view["buildings"]), 1)
        self.assertAlmostEqual(view["buildings"][0]["h"], 4.0, delta=0.2)

    def test_point_cloud_alone_sees_outside(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            sample.write(d)
            x, y = np.meshgrid(np.arange(-60, 120.0, 1.0), np.arange(-60, 120.0, 1.0))
            header = laspy.LasHeader(point_format=6, version="1.4")
            header.offsets, header.scales = [sample.E0, sample.N0, 0], [0.001] * 3
            header.add_crs(sample.UTM)
            cloud = laspy.LasData(header)
            cloud.x, cloud.y, cloud.z = x.ravel() + sample.E0, y.ravel() + sample.N0, 900 + 0.02 * x.ravel()
            cloud.classification = np.full(x.size, 2, dtype=np.uint8)
            cloud.write(d / "wide.laz")
            site = project.load_site("s", d / "boundary.kml", laz=d / "wide.laz")
        self.assertIsNotNone(site.around)
        self.assertIsNotNone(site.view)
        earth = project.plan(site, {})["earthwork"]
        self.assertIsNotNone(earth["around"])

    def test_local_coordinates_are_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            sample.write(d)
            with rasterio.open(d / "dsm.tif") as src:
                data, profile = src.read(), src.profile
            profile.update(crs='LOCAL_CS["unnamed",UNIT["metre",1]]')
            with rasterio.open(d / "local.tif", "w", **profile) as out:
                out.write(data)
            site = project.load_site("s", d / "boundary.kml", dtm=d / "dtm.tif", dsm=d / "local.tif")
        self.assertTrue(any("no coordinate system" in n for n in site.notes))

    def test_site_check(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            sample.write(d)
            site = project.load_site("s", d / "boundary.kml", dtm=d / "dtm.tif", dsm=d / "dsm.tif")
            items = project.plan(site, {})["earthwork"]["checks"]
        titles = [c["title"] for c in items]
        self.assertIn("Public sewer by gravity", titles)
        self.assertIn("Soil strength", titles)
        self.assertTrue(all(c["status"] in ("ok", "act", "unknown") and c["text"] for c in items))


if __name__ == "__main__":
    unittest.main(verbosity=2)
