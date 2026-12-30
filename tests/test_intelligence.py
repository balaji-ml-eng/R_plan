"""Chatbot intelligence: project reading, spatial queries and action routing.

The model is always mocked, so these tests use no API calls. Fixtures are synthetic.
"""
import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

from shapely import affinity
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402
from planner import actions, assistant, project_intelligence as intelligence, vlm  # noqa: E402

FT = 0.3048


def rings(shape):
    return [[[round(x, 2), round(y, 2)] for x, y in shape.exterior.coords]]


def rect(no, x, y, width_ft, depth_ft, turn=0, **extra):
    shape = box(x, y, x + width_ft * FT, y + depth_ft * FT)
    return {"no": no, "rings": rings(affinity.rotate(shape, turn, origin=(0, 0))), **extra}


def outline(no, *points):
    return {"no": no, "rings": [[list(p) for p in (*points, points[0])]]}


def context_of(plots, **extra):
    return {"plot_numbers": [p["no"] for p in plots], "plot_geometry": plots, **extra}


def mixed():
    """Two 20x30, two 30x40, one 40x60 and a triangle whose bounding box looks like a 20x30."""
    return context_of([
        rect(1, 0, 0, 20, 30), rect(2, 10, 0, 30, 20),  # the second one lies sideways
        rect(3, 20, 0, 30, 40), rect(4, 34, 0, 30, 40),
        rect(5, 48, 0, 40, 60),
        outline(6, (65, 0), (71.096, 0), (65, 9.144)),
    ])


class Base(unittest.TestCase):
    def ask(self, text, context, found=None, reply="", server=None):
        """Run one chat turn with the model returning `found`."""
        answer = {"actions": found or [], "reply": reply, "provider": "mock"}
        with mock.patch.object(assistant, "ask_model", return_value=answer):
            return assistant.answer(text, context, server)

    def query(self, context, intent="show", server=None, **settings):
        where = settings.pop("where", {})
        action = {"type": "query_plots", "intent": intent, "where": where, **settings}
        return self.ask("tell me about these", context, [action], server=server)

    def shown(self, result):
        self.assertEqual([a["type"] for a in result["actions"]], ["filter_plots"], result["reply"])
        return result["actions"][0]["plots"]


class RoutingTests(Base):
    def test_families(self):
        cases = {"planning": "set", "geometry": "create_object", "visualization": "camera",
                 "query": "query_plots", "unsupported": "demolish"}
        for family, kind in cases.items():
            self.assertEqual(actions.family({"type": kind}), family, kind)
        for bad in (None, "set", {}, {"type": ["set"]}):
            self.assertEqual(actions.family(bad), "unsupported")

    def test_incompatible_sets_run_nothing(self):
        road = {"type": "set", "key": "road_width", "value": 12}
        size = {"type": "set", "key": "plot_size", "value": "40x60"}
        edit = {"type": "plot", "no": 1, "to": "park"}
        cases = [
            [road, {"type": "demolish"}], [{"type": "undo"}, road], [size, edit],
            [{"type": "option", "value": 2}, edit], [road, {"type": "filter_plots", "plots": [1]}],
            [road, {"type": "delete_object", "id": "a"}], [road, {"type": "query_plots"}],
            [{"type": "camera", "mode": "top"}, {"type": "highlight", "plots": [1]}],
        ]
        for found in cases:
            with self.subTest(found=found):
                result = self.ask("do it", mixed(), found)
                self.assertEqual(result["actions"], [], result["reply"])

    def test_one_invalid_step_cancels_the_rest(self):
        road = {"type": "set", "key": "road_width", "value": 12}
        for bad in ({"type": "plot", "no": 99, "to": "park"}, {"type": "set", "key": ["x"], "value": 1},
                    {"type": "set", "key": "park_pct", "value": True}, {"type": "option", "value": True},
                    {"type": "plot", "no": 1, "to": {}}):
            with self.subTest(bad=bad):
                good = {"type": "plot", "no": 2, "to": "park"} if bad["type"] == "plot" else road
                result = self.ask("do it", mixed(), [good, bad])
                self.assertEqual(result["actions"], [])
                self.assertIn("Nothing was changed", result["reply"])

    def test_existing_planning_actions_still_work(self):
        found = [{"type": "set", "key": "road_width", "value": 40}, {"type": "road_side", "value": "north"},
                 {"type": "layer", "key": "houses", "value": False}]
        result = self.ask("widen the road", mixed(), found)
        self.assertEqual([a["type"] for a in result["actions"]], ["set", "road_side", "layer"])
        self.assertEqual(result["actions"][0]["value"], 24)

    def test_single_object_generation_still_works(self):
        part = {"shape": "box", "size": [3, 3, 3], "offset": [0, 0, 0]}
        context = mixed()
        context["keeps_illustrations"] = True
        made = self.ask("build a shed on plot 5", context,
                        [{"type": "create_object", "plot_no": 5, "name": "Shed", "parts": [part]}])
        self.assertEqual(made["actions"][0]["type"], "create_object", made["reply"])
        context["generated_objects"] = [made["actions"][0]["object"]]
        gone = self.ask("delete it", context,
                        [{"type": "delete_object", "id": context["generated_objects"][0]["id"]}])
        self.assertEqual(gone["actions"][0]["type"], "delete_object")

    def test_looking_is_never_turned_into_redesigning(self):
        redesign = [{"type": "set", "key": "plot_size", "value": "20x30"}]
        result = self.ask("how many 20x30 plots are there?", mixed(), redesign)
        self.assertEqual(result["actions"], [])
        self.assertIn("generate a new layout", result["reply"])
        result = self.ask("generate a new layout with 20x30 plots", mixed(), redesign)
        self.assertEqual(result["actions"], redesign)

    def test_unsupported_instruction_and_invented_numbers(self):
        result = self.ask("fly me to the moon", mixed())
        self.assertEqual(result["reply"], "This operation is not supported yet.")
        result = self.ask("how many plots are there?", mixed(), reply="There are 999 plots.")
        self.assertNotIn("999", result["reply"])

    def test_provider_outage_is_reported(self):
        with mock.patch.object(assistant, "ask_model", side_effect=vlm.AIProviderError("down")):
            result = assistant.answer("make it nicer", mixed())
        self.assertEqual(result["actions"], [])
        self.assertIn("temporarily unavailable", result["reply"])

    def test_waterfall_falls_back_to_the_second_provider(self):
        good = {"actions": [], "reply": "ok"}
        with mock.patch.object(vlm, "ask_qwen", side_effect=vlm.AIProviderError("no key")), \
             mock.patch.object(vlm, "ask_gemma", return_value=good), \
             mock.patch.dict("os.environ", {"AI_FALLBACK_ENABLED": "true"}):
            self.assertEqual(vlm.ask_ai("s", "u")["provider"], "gemma")

    def test_model_context_is_summarised_for_large_layouts(self):
        plots = [rect(n, n * 10, 0, 30, 40) for n in range(1, 101)]
        with mock.patch.object(assistant, "ask_ai", return_value={}) as sent:
            assistant.ask_model("make plot 7 taller", context_of(plots, roads=[rings(box(0, -9, 1000, 0))]))
        user = sent.call_args[0][1]
        self.assertIn('"30x40": 100', user)
        self.assertIn('"no": 7,', user)
        self.assertNotIn('"no": 8,', user)
        self.assertNotIn('"roads":', user)


class ProjectTests(Base):
    def test_uniform_layout(self):
        context = context_of([rect(n, n * 10, 0, 30, 40) for n in range(1, 7)])
        self.assertEqual(self.shown(self.query(context, where={"sizes": ["30x40"]})), [1, 2, 3, 4, 5, 6])
        self.assertEqual(self.shown(self.query(context, where={"sizes": ["40x60"]})), [])

    def test_mixed_layout_dimensions(self):
        plots = intelligence.build_project(mixed()).plots
        self.assertEqual([p.size for p in plots], ["20x30", "20x30", "30x40", "30x40", "40x60", None])
        self.assertTrue(all(abs(p.width_ft - 30) < 0.1 and abs(p.depth_ft - 40) < 0.1 for p in plots[2:4]))

    def test_rotated_plots_keep_their_size(self):
        context = context_of([rect(n, n * 12, 5, 30, 40, turn=37) for n in range(1, 5)])
        project = intelligence.build_project(context)
        self.assertEqual({p.size for p in project.plots}, {"30x40"})
        self.assertAlmostEqual(project.plots[0].orientation_deg, 127, delta=0.5)

    def test_non_standard_and_irregular_plots(self):
        context = context_of([rect(1, 0, 0, 25, 35),
                              outline(2, (20, 0), (32, 0), (29, 12), (20, 9))])
        odd, irregular = intelligence.build_project(context).plots
        self.assertEqual((odd.size, odd.standard), ("25x35", False))
        self.assertIsNone(irregular.size)
        self.assertFalse(irregular.rectangular)
        self.assertEqual(self.shown(self.query(context, where={"rectangular": False})), [2])

    def test_empty_project(self):
        for context in ({}, context_of([]), {"plot_geometry": "junk"}):
            for text in ("show only 20x30 plots", "highlight all 30x40 plots in red"):
                result = self.ask(text, context)
                self.assertEqual(result["actions"], [])
                self.assertIn("no usable plot data", result["reply"])

    def test_invalid_geometry_is_skipped_and_reported(self):
        bowtie = outline(2, (0, 0), (5, 5), (5, 0), (0, 5))
        broken = [bowtie, {"no": 3}, {"rings": []}, None, {"no": 4, "rings": [[[0, "a"], [1, 1], [2, 0]]]},
                  {"no": 5, "rings": [[[0, float("nan")], [1, 1], [2, 0]]]}]
        context = context_of([rect(1, 20, 0, 30, 40)])
        context["plot_geometry"] += broken
        project = intelligence.build_project(context)
        self.assertEqual([p.no for p in project.plots], [1])
        self.assertEqual(len(project.invalid), 6)
        result = self.query(context, where={"sizes": ["30x40"]})
        self.assertEqual(self.shown(result), [1])
        self.assertIn("could not be checked", result["reply"])

    def test_missing_metadata_is_admitted(self):
        for where, words in ((
                {"status": "available"}, "no sale or occupancy records"),
                ({"category": ["corner"]}, "no plot category"),
                ({"near": "main_road"}, "not available"),
                ({"near": "park"}, "not available")):
            with self.subTest(where=where):
                result = self.query(mixed(), where=where)
                self.assertEqual(result["actions"], [])
                self.assertIn(words, result["reply"])
        result = self.ask("how much road?", mixed(), [{"type": "project_summary", "topic": "land_use", "use": "roads"}])
        self.assertIn("not available", result["reply"])
        result = self.ask("can 20x30 fit?", mixed(), [{"type": "feasibility", "size": "20x30"}])
        self.assertIn("cannot be calculated", result["reply"])

    def test_occupancy_when_recorded(self):
        context = context_of([rect(1, 0, 0, 30, 40, status="sold"), rect(2, 10, 0, 30, 40, status="available"),
                              rect(3, 20, 0, 30, 40, occupied=False), rect(4, 30, 0, 30, 40)])
        self.assertEqual(self.shown(self.query(context, where={"status": "available"})), [2, 3])
        result = self.query(context, "count", where={"status": "occupied"})
        self.assertIn("1 plot marked occupied: 1.", result["reply"])
        self.assertIn("not recorded for 1 plot", result["reply"])


class QueryTests(Base):
    def test_single_and_multiple_categories(self):
        self.assertEqual(self.shown(self.query(mixed(), where={"sizes": ["20x30"]})), [1, 2])
        self.assertEqual(self.shown(self.query(mixed(), where={"sizes": ["20x30", "30x40"]})), [1, 2, 3, 4])

    def test_local_wording_needs_no_model(self):
        with mock.patch.object(assistant, "ask_model", side_effect=AssertionError("model called")):
            both = assistant.answer("Show 20x30 and 30x40 plots.", mixed())
            red = assistant.answer("Highlight all 30x40 plots in red", mixed())
            every = assistant.answer("show all plots", mixed())
        self.assertEqual(self.shown(both), [1, 2, 3, 4])
        self.assertEqual(red["actions"], [{"type": "highlight", "plots": [3, 4], "color": "#ff3333"}])
        self.assertIsNone(self.shown(every))

    def test_area_filters_respect_the_boundary_value(self):
        # A 30x40 plot is exactly 1200 sq ft, give or take coordinate rounding.
        larger = self.query(mixed(), where={"min_area_sqft": 1200})
        at_least = self.query(mixed(), where={"min_area_sqft": 1200, "inclusive": True})
        self.assertEqual(self.shown(larger), [5])
        self.assertEqual(self.shown(at_least), [3, 4, 5])

    def test_largest_and_smallest(self):
        largest = self.query(mixed(), "details", sort="area_desc", limit=1)
        self.assertIn("Plot 5: 40x60 ft", largest["reply"])
        smallest = self.query(mixed(), sort="area_asc", limit=1)
        self.assertEqual(self.shown(smallest), [6])
        self.assertEqual(self.shown(self.query(mixed(), sort="area_desc", limit=3)), [3, 4, 5])
        self.assertEqual(self.shown(self.query(mixed(), sort="area_asc", limit=3)), [1, 2, 6])

    def test_ties_are_disclosed(self):
        context = context_of([rect(n, n * 10, 0, 30, 40) for n in range(1, 9)])
        five = self.query(context, sort="area_desc", limit=5)
        self.assertEqual(self.shown(five), [1, 2, 3, 4, 5])
        self.assertIn("8 plots share the area", five["reply"])
        self.assertEqual(len(self.shown(self.query(context, sort="area_desc", limit=1))), 8)

    def test_counts_and_totals_are_calculated(self):
        count = self.query(mixed(), "count", where={"sizes": ["20x30"]})
        self.assertEqual(count["actions"], [])
        self.assertIn("2 plots of size 20x30 ft: 1, 2.", count["reply"])
        total = self.query(mixed(), "total_area", where={"sizes": ["40x60"]})
        self.assertIn("2,400 sq ft", total["reply"])
        summary = self.ask("categories", mixed(), [{"type": "project_summary", "topic": "categories"}])
        for words in ("20x30 ft: 2 plots", "30x40 ft: 2 plots", "40x60 ft: 1 plot", "irregular: 1 plot"):
            self.assertIn(words, summary["reply"])

    def test_spatial_relationships_and_land_use(self):
        context = mixed()
        context.update(boundary=[[0, -10], [90, -10], [90, 40], [0, 40]], public_road=[[0, -10], [0, 40]],
                       roads=[rings(box(0, -6, 80, 0))], park=[rings(box(49, 20, 60, 30))])
        near = self.query(context, where={"near": "main_road", "within_m": 10.5})
        self.assertEqual(self.shown(near), [1, 2])
        self.assertEqual(self.shown(self.query(context, where={"near": "park", "within_m": 5})), [5])
        details = self.query(context, "details", where={"plots": [3]})
        self.assertIn("faces south", details["reply"])
        roads = self.ask("road share?", context, [{"type": "project_summary", "topic": "land_use", "use": "roads"}])
        self.assertIn("Roads: 10.7% of the land", roads["reply"])  # 480 of 4500 m2

    def test_bad_queries_change_nothing(self):
        for settings in ({"where": {"colour": "red"}}, {"where": {"sizes": ["big"]}}, {"where": {"sizes": []}},
                         {"where": {"plots": [99]}}, {"where": {"min_area_sqft": "1"}}, {"where": {"within_m": 3}},
                         {"sort": "price"}, {"limit": 0}, {"color": "red"}, {"group": 1}):
            with self.subTest(settings=settings):
                self.assertEqual(self.query(mixed(), **settings)["actions"], [])

    def test_filtering_does_not_modify_the_project(self):
        context = mixed()
        before = copy.deepcopy(context)
        self.query(context, where={"sizes": ["20x30"]}, sort="area_desc")
        self.ask("highlight all 30x40 plots in red", context)
        self.assertEqual(context, before)

    def test_projects_do_not_leak_into_each_other(self):
        first = context_of([rect(1, 0, 0, 20, 30)], project_id="a")
        second = context_of([rect(7, 0, 0, 40, 60)], project_id="b")
        self.assertEqual(self.shown(self.query(first)), [1])
        self.assertEqual(self.shown(self.query(second)), [7])
        self.assertEqual(self.shown(self.query(first, where={"sizes": ["40x60"]})), [])


class ApiTests(Base):
    """The real planning engine and /api/chat, with the context the current frontend sends."""

    @classmethod
    def setUpClass(cls):
        cls.key = app.load_sample()["id"]
        cls.option = app.make_plan(cls.key, {})["options"][0]
        cls.context = {
            "plot_numbers": [p["no"] for p in cls.option["plots"]], "areas": cls.option["areas"],
            "settings": {"plot_size": "30x40"}, "generated_objects": [],
            "plot_geometry": [{"no": p["no"], "rings": p["rings"]} for p in cls.option["plots"]],
        }

    def chat(self, found, context=None, text="about the project"):
        with mock.patch.object(assistant, "ask_model",
                               return_value={"actions": found, "reply": "", "provider": "mock"}):
            result = app.chat({"message": text, "context": context or self.context})
        self.assertEqual(set(result), {"actions", "model", "provider", "reply"})
        return result

    def test_server_matches_the_context_to_its_own_project(self):
        server = intelligence.resolve(self.context, app.SITES, app.PLANS)
        self.assertEqual(server["project_id"], self.key)
        self.assertTrue(server["roads"] and server["public_road"])
        near = self.chat([{"type": "query_plots", "where": {"near": "main_road"}}])
        self.assertTrue(0 < len(self.shown(near)) < len(self.context["plot_geometry"]), near["reply"])
        park = self.chat([{"type": "project_summary", "topic": "land_use", "use": "park"}])
        self.assertIn(f"Park: {self.option['areas'][2]['pct']:g}%", park["reply"])

    def test_unknown_geometry_is_not_matched(self):
        other = context_of([rect(n, n * 10, 0, 30, 40) for n in range(1, len(self.context["plot_geometry"]) + 1)])
        self.assertIsNone(intelligence.resolve(other, app.SITES, app.PLANS))
        self.assertIsNone(intelligence.resolve({"plot_geometry": [{"no": 1}]}, app.SITES, app.PLANS))

    def test_capacity_is_calculated_without_replacing_the_layout(self):
        before = copy.deepcopy([[(n, p.wkt) for n, p in o["numbered"]] for o in app.PLANS[self.key]])
        cached = set(app.SITES[self.key].cache)
        result = self.chat([{"type": "feasibility", "size": "20x30"}], text="how many 20x30 plots could fit?")
        self.assertEqual(result["actions"], [])
        self.assertRegex(result["reply"], r"could fit as: \d+")
        self.assertEqual(before, [[(n, p.wkt) for n, p in o["numbered"]] for o in app.PLANS[self.key]])
        self.assertEqual(cached, set(app.SITES[self.key].cache))


if __name__ == "__main__":
    unittest.main(verbosity=2)
