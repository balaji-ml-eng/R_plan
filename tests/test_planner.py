import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Polygon

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from planner import assistant, files, layout, project, sample  # noqa: E402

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
                    self.assertLess(o["roads"].difference(core).area, 0.03 * o["roads"].area)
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

        e = project.plan(a, {})["earthwork"]
        self.assertLess(abs(e["spare_m3"]), 5)
        self.assertLessEqual(e["max_depth_m"], 2.0)
        self.assertGreater(e["cut_m3"], 0)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
