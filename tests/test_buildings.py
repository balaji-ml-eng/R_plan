"""Multiple-building generation, placement and batch validation. The model is mocked."""
import copy
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from shapely import affinity
from shapely.geometry import Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402
from planner import assistant  # noqa: E402

FT = 0.3048


def plot(no, shape, **extra):
    return {"no": no, "rings": [[[round(x, 2), round(y, 2)] for x, y in shape.exterior.coords]], **extra}


def rect(no, x, y, width_ft, depth_ft, turn=0, **extra):
    shape = box(x, y, x + width_ft * FT, y + depth_ft * FT)
    return plot(no, affinity.rotate(shape, turn, origin=(x, y)), **extra)


def context_of(plots, batch=True, **extra):
    return {"plot_numbers": [p["no"] for p in plots], "plot_geometry": plots,
            "generated_objects": [], "batch_geometry": batch, "keeps_illustrations": True, **extra}


def row(count=6, width=30, depth=40, **extra):
    return context_of([rect(n, n * 12, 0, width, depth) for n in range(1, count + 1)], **extra)


def footprints(obj):
    """Each part's footprint in world coordinates, exactly as the viewer draws it."""
    for part in obj["parts"]:
        w, d, _ = part["size"]
        x, y, _ = part["offset"]
        shape = affinity.rotate(box(x - w / 2, y - d / 2, x + w / 2, y + d / 2),
                                part.get("rotation_deg", 0), origin=(x, y))
        shape = affinity.rotate(shape, obj["angle"], origin=(0, 0), use_radians=True)
        yield affinity.translate(shape, obj["x"], obj["y"])


def generate(count=1, building=None, **extra):
    return {"type": "generate_buildings", "count": count, "building": building or {}, **extra}


class Base(unittest.TestCase):
    def ask(self, context, found, text="please do it"):
        answer = {"actions": found, "reply": "", "provider": "mock"}
        with mock.patch.object(assistant, "ask_model", return_value=answer):
            return assistant.answer(text, context)

    def build(self, context, *found, **kwargs):
        """Apply a request the way a batch-aware viewer would, keeping the objects in the context."""
        result = self.ask(context, list(found), **kwargs)
        self.assertTrue(result["actions"], result["reply"])
        objects = {o["id"]: o for o in context["generated_objects"]}
        for action in result["actions"]:
            if action["type"] == "delete_object":
                del objects[action["id"]]
            else:
                objects[action["object"]["id"]] = action["object"]
        context["generated_objects"] = list(objects.values())
        return result

    def refused(self, context, *found, words="", **kwargs):
        before = copy.deepcopy(context)
        result = self.ask(context, list(found), **kwargs)
        self.assertEqual(result["actions"], [], result["reply"])
        self.assertIn(words, result["reply"])
        self.assertEqual(context, before)
        return result["reply"]

    def assert_inside(self, context):
        shapes = {p["no"]: Polygon(p["rings"][0]) for p in context["plot_geometry"]}
        for obj in context["generated_objects"]:
            allowed = shapes[obj["plot_no"]].buffer(0.02)
            self.assertTrue(all(allowed.covers(f) for f in footprints(obj)), f"plot {obj['plot_no']}")


class GenerationTests(Base):
    def test_several_houses_with_unique_ids(self):
        context = row()
        self.build(context, generate(5))
        objects = context["generated_objects"]
        self.assertEqual(sorted(o["plot_no"] for o in objects), [1, 2, 3, 4, 5])
        self.assertEqual(len({o["id"] for o in objects}), 5)
        self.assertTrue(all(o["spec"]["type"] == "house" and len(o["parts"]) <= 64 for o in objects))
        self.assert_inside(context)

    def test_every_standard_size_holds_a_house_and_a_car(self):
        for width, depth in ((20, 30), (20, 40), (30, 40), (30, 50), (40, 50), (40, 60), (50, 80), (60, 80)):
            with self.subTest(f"{width}x{depth}"):
                context = row(1, width, depth)
                self.build(context, generate(building={"features": ["parking"]}))
                self.assert_inside(context)

    def test_two_kinds_on_their_own_plots(self):
        context = context_of([rect(1, 0, 0, 30, 40), rect(2, 12, 0, 40, 60), rect(3, 28, 0, 40, 60),
                              rect(4, 44, 0, 30, 40)])
        self.build(context, generate(1, {"type": "commercial"}),
                   generate(2, {"type": "villa"}, where={"sizes": ["40x60"]}))
        found = {o["plot_no"]: o["spec"]["type"] for o in context["generated_objects"]}
        self.assertEqual((found[2], found[3]), ("villa", "villa"))
        self.assertEqual(sorted(found.values()), ["commercial", "villa", "villa"])

    def test_floors_features_and_dimensions(self):
        context = row(1, 40, 60)
        self.build(context, generate(building={"floors": 3, "width_ft": 20, "depth_ft": 20, "roof": "flat",
                                               "features": ["garage", "swimming_pool", "garden"]}))
        obj = context["generated_objects"][0]
        self.assertEqual(obj["spec"]["features"], ["garage", "pool", "garden"])
        self.assertAlmostEqual(obj["spec"]["width_m"], 20 * FT, places=2)
        walls = obj["parts"][0]["size"]
        self.assertAlmostEqual(walls[0], 20 * FT - 0.2, places=2)
        self.assertAlmostEqual(walls[2], 9.0)
        self.assertIn("water", {p["material"] for p in obj["parts"]})
        self.assert_inside(context)

    def test_rotated_irregular_and_concave_plots(self):
        shapes = {
            "rotated": [rect(n, n * 20, 0, 30, 40, turn=33) for n in (1, 2)],
            "trapezium": [plot(1, Polygon([(0, 0), (14, 0), (11, 15), (1, 13)]))],
            "L shape": [plot(1, Polygon([(0, 0), (20, 0), (20, 7), (7, 7), (7, 20), (0, 20)]))],
        }
        for name, plots in shapes.items():
            with self.subTest(name):
                context = context_of(plots)
                self.build(context, generate("all"))
                self.assertEqual(len(context["generated_objects"]), len(plots))
                self.assert_inside(context)

    def test_house_faces_its_road(self):
        context = row(1, roads=[[[[0, -12], [60, -12], [60, 0], [0, 0]]]],
                      public_road=[[0, -12], [60, -12]])
        self.build(context, generate(building={"features": ["parking"]}, facing="main_road"))
        obj = context["generated_objects"][0]
        parking = next(p for p in obj["parts"] if p["color"] == "#55585c")
        world = affinity.rotate(box(*(parking["offset"][:2] * 2)).centroid, obj["angle"],
                                origin=(0, 0), use_radians=True)
        self.assertLess(world.y, 0)  # the car stands on the road side of the plot centre

    def test_car_stands_beside_the_house_on_a_shallow_plot(self):
        context = row(1, 40, 30, roads=[[[[0, -12], [60, -12], [60, 0], [0, 0]]]])
        self.build(context, generate(building={"features": ["parking", "garden"]}, facing="road"))
        self.refused(row(1, 16, 30), generate(building={"features": ["parking", "garage"]}), words="too small")
        context = row(1, 40, 30)
        self.build(context, generate(building={"features": ["parking"]}, facing="south"))
        obj = context["generated_objects"][0]
        walls, parking = obj["parts"][0], next(p for p in obj["parts"] if p["color"] == "#55585c")
        self.assertGreater(walls["offset"][0] - walls["size"][0] / 2,
                           parking["offset"][0] + parking["size"][0] / 2)
        self.assert_inside(context)

    def test_facing_needs_known_roads(self):
        self.refused(row(), generate(facing="road"), words="road frontage")
        self.refused(row(), generate(facing="main_road"), words="not available")

    def test_shortfall_is_reported_and_partial_needs_agreement(self):
        context = row(3)
        wish = generate(5, allow_partial=True)  # the model may not grant this itself
        reply = self.refused(context, wish, words="5 were requested")
        self.assertIn("3 can take", reply)
        context["recent_messages"] = [{"from": "ai", "text": reply}]
        self.build(context, wish, text="yes")
        self.assertEqual(len(context["generated_objects"]), 3)

    def test_occupied_and_built_plots_are_left_alone(self):
        context = context_of([rect(1, 0, 0, 30, 40, occupied=True), rect(2, 12, 0, 30, 40, status="sold"),
                              rect(3, 24, 0, 30, 40)])
        reply = self.refused(context, generate("all"), words="physically occupied")
        self.assertIn("2 can take", reply)
        self.build(context, generate(2))
        self.assertEqual(sorted(o["plot_no"] for o in context["generated_objects"]), [2, 3])
        self.refused(context, generate(1), words="already have a generated building")

    def test_available_plots_are_never_assumed(self):
        self.refused(row(), generate("all", where={"status": "available"}), words="no sale or occupancy")

    def test_too_small_and_bad_requests(self):
        self.refused(row(2, 10, 10), generate(), words="too small")
        for bad, words in (({"floors": 40}, "floors"), ({"type": "castle"}, "types"), ({"basement": 1}, "basement"),
                           ({"features": ["helipad"]}, "helipad"), ({"wall_color": "red"}, "#rrggbb")):
            with self.subTest(bad):
                self.refused(row(), generate(building=bad), words=words)
        self.refused(row(), generate("lots"), words="how many")
        self.refused({}, generate(), words="no usable plot data")


class ChangeTests(Base):
    def setUp(self):
        self.context = context_of([rect(n, n * 16, 0, 40, 60) for n in range(1, 6)])
        self.build(self.context, generate(1, {"type": "villa", "features": ["pool"]}, where={"plots": [1]}),
                   generate(1, {"type": "house"}, where={"plots": [2]}),
                   generate(1, {"type": "commercial"}, where={"plots": [3]}))

    def by_plot(self):
        return {o["plot_no"]: o for o in self.context["generated_objects"]}

    def test_change_all_residential_floors(self):
        before = self.by_plot()
        self.build(self.context, {"type": "modify_buildings", "target": {"types": ["residential"]},
                                  "changes": {"floors": 3}})
        after = self.by_plot()
        self.assertEqual([after[n]["spec"]["floors"] for n in (1, 2, 3)], [3, 3, 3])
        self.assertEqual({n: o["id"] for n, o in after.items()}, {n: o["id"] for n, o in before.items()})
        for no in (1, 2):
            self.assertAlmostEqual(after[no]["angle"], before[no]["angle"])
        self.assert_inside(self.context)

    def test_remove_pools_and_add_parking(self):
        self.build(self.context, {"type": "modify_buildings", "target": {"all": True},
                                  "changes": {"remove_features": ["pool"]}})
        self.assertEqual(self.by_plot()[1]["spec"]["features"], [])
        self.assertNotIn("water", {p["material"] for p in self.by_plot()[1]["parts"]})
        self.build(self.context, {"type": "modify_buildings", "target": {"types": ["commercial"]},
                                  "changes": {"add_features": ["parking"]}})
        self.assertEqual(self.by_plot()[3]["spec"]["features"], ["parking"])
        self.assert_inside(self.context)

    def test_duplicate_and_remove(self):
        self.build(self.context, {"type": "duplicate_building", "from_plot": 1, "count": 2})
        self.assertEqual(self.by_plot()[4]["spec"], self.by_plot()[1]["spec"])
        self.assertEqual(sorted(self.by_plot()), [1, 2, 3, 4, 5])
        self.build(self.context, {"type": "remove_buildings", "target": {"types": ["villa"]}})
        self.assertEqual(sorted(self.by_plot()), [2, 3])

    def test_replace_in_one_request(self):
        self.build(self.context, {"type": "remove_buildings", "target": {"plots": [2]}},
                   generate(1, {"type": "apartment"}, where={"plots": [2]}))
        self.assertEqual(self.by_plot()[2]["spec"]["type"], "apartment")

    def test_custom_objects(self):
        part = {"shape": "box", "size": [3, 3, 3], "offset": [0, 0, 0]}
        self.build(self.context, {"type": "create_object", "plot_no": 4, "name": "Tower", "parts": [part],
                                  "_frame": {"x": 999, "y": 999, "angle": 0}, "_spec": {"type": "villa"}})
        tower = self.by_plot()[4]
        self.assertNotIn("spec", tower)
        self.assertLess(tower["x"], 100)
        self.refused(self.context, {"type": "modify_buildings", "target": {"plots": [4]},
                                    "changes": {"floors": 2}}, words="custom design")
        self.build(self.context, {"type": "duplicate_building", "from_plot": 4, "count": 1})
        self.assertEqual(self.by_plot()[5]["parts"], tower["parts"])

    def test_batch_is_atomic(self):
        good = {"type": "delete_object", "id": self.by_plot()[1]["id"]}
        part = {"shape": "box", "size": [99, 3, 3], "offset": [0, 0, 0]}
        for bad, words in (({"type": "delete_object", "id": "nope"}, "not found"),
                           ({"type": "create_object", "plot_no": 4, "parts": [part]}, "exceed"),
                           ({"type": "create_object", "plot_no": 2,
                             "parts": [{**part, "size": [2, 2, 3]}]}, "would overlap"),
                           (good, "changed twice")):
            with self.subTest(words):
                self.refused(self.context, good, bad, words=words)
        self.refused(self.context, good, {"type": "set", "key": "road_width", "value": 9}, words="separately")

    def test_batch_limit(self):
        with mock.patch.dict("os.environ", {"TERRAPLOT_MAX_BATCH": "2"}):
            self.refused(self.context, {"type": "remove_buildings", "target": {"all": True}}, words="limit")
            self.refused(self.context, generate(3), words="at most 2")

    def test_viewer_without_batch_support_is_never_sent_a_partial_job(self):
        self.context["batch_geometry"] = False
        self.refused(self.context, {"type": "remove_buildings", "target": {"all": True}}, words="one per message")
        self.build(self.context, generate(1, where={"plots": [4]}))

    def test_looking_does_not_generate(self):
        self.refused(self.context, generate(), words="inspect", text="show me the houses")

    def test_model_gets_specs_not_parts(self):
        with mock.patch.object(assistant, "ask_ai", return_value={}) as sent:
            assistant.ask_model("make them taller", self.context)
        user = sent.call_args[0][1]
        self.assertIn('"building":', user)
        self.assertNotIn('"shape":', user)


class SampleProjectTests(Base):
    def test_fill_a_real_layout(self):
        key = app.load_sample()["id"]
        option = app.make_plan(key, {})["options"][0]
        context = context_of([{"no": p["no"], "rings": p["rings"]} for p in option["plots"]],
                             areas=option["areas"])
        action = generate("all", {"features": ["parking", "garden"]}, facing="road")
        started = time.time()
        with mock.patch.object(assistant, "ask_model",
                               return_value={"actions": [action], "reply": "", "provider": "mock"}):
            result = app.chat({"message": "build houses on every plot", "context": context})
        self.assertEqual(len(result["actions"]), option["count"], result["reply"])
        self.assertLess(time.time() - started, 10)
        context["generated_objects"] = [a["object"] for a in result["actions"]]
        self.assert_inside(context)


if __name__ == "__main__":
    unittest.main(verbosity=2)
