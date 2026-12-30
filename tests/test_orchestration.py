"""Conversation context, object relationships and tool selection. The model is mocked or down.

Fixtures are synthetic; none of the sentences is matched literally by the code.
"""
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

from shapely.geometry import Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from planner import assistant, commands, entities, memory, operations, tools, vlm  # noqa: E402

W, D = 9.144, 12.192  # 30 x 40 ft


def plot(no, x, width=W, depth=D):
    return {"no": no, "rings": [[[round(px, 3), round(py, 3)] for px, py in box(x, 0, x + width, depth).exterior.coords]]}


class Chat:
    """A viewer: keeps the objects the server returns and sends them back."""

    def __init__(self, test, plots=None, **extra):
        plots = plots or [plot(n, n * 12) for n in (1, 2, 3)]
        self.test = test
        self.context = {"plot_numbers": [p["no"] for p in plots], "plot_geometry": plots,
                        "generated_objects": [], "recent_messages": [], **extra}
        self.model_calls = 0

    def say(self, text, found=None):
        def model(*_):
            self.model_calls += 1
            if found is None:
                raise vlm.AIProviderError("down")
            return {"actions": found, "reply": "", "provider": "mock"}
        with mock.patch.object(assistant, "ask_model", side_effect=model):
            result = assistant.answer(text, self.context)
        objects = {o["id"]: o for o in self.context["generated_objects"]}
        for action in result["actions"]:
            if action["type"] == "delete_object":
                del objects[action["id"]]
            elif "object" in action:
                objects[action["object"]["id"]] = action["object"]
        self.context["generated_objects"] = list(objects.values())
        self.context["recent_messages"] += [{"from": "you", "text": text}, {"from": "ai", "text": result["reply"]}]
        return result

    def done(self, text, found=None):
        result = self.say(text, found)
        self.test.assertTrue(result["actions"], result["reply"])
        return result

    def asked(self, text, words, found=None):
        result = self.say(text, found)
        self.test.assertEqual(result["actions"], [], result["reply"])
        self.test.assertIn(words, result["reply"])
        return result

    def objects(self, kind=None, plot_no=None):
        return [o for o in self.context["generated_objects"]
                if kind in (None, entities.classify(o)) and plot_no in (None, o["plot_no"])]

    def only(self, kind=None, plot_no=None):
        found = self.objects(kind, plot_no)
        self.test.assertEqual(len(found), 1, [o["name"] for o in found])
        return found[0]

    def check_geometry(self):
        shapes = {p["no"]: Polygon(p["rings"][0]) for p in self.context["plot_geometry"]}
        objects = self.context["generated_objects"]
        for obj in objects:
            allowed = shapes[obj["plot_no"]].buffer(0.02)
            self.test.assertTrue(all(allowed.covers(s) for s, _, _ in entities.solids(obj)), obj["name"])
        for i, a in enumerate(objects):
            for b in objects[i + 1:]:
                if a["plot_no"] == b["plot_no"]:
                    self.test.assertFalse(entities.collides(a, b), (a["name"], b["name"]))


class Base(unittest.TestCase):
    def setUp(self):
        memory.clear()

    def chat(self, **kwargs):
        return Chat(self, keeps_illustrations=True, **kwargs)


class ContextTests(Base):
    def test_missing_plot_is_asked_and_the_request_continues_without_the_model(self):
        chat = self.chat()
        chat.asked("create a swimming pool", "Which plot")
        chat.done("in plot 3")
        self.assertEqual(chat.only("swimming_pool")["plot_no"], 3)
        self.assertEqual(chat.model_calls, 0)

    def test_missing_angle_then_a_bare_number(self):
        chat = self.chat()
        chat.done("add a pool on plot 1")
        before = chat.only()["angle"]
        chat.asked("rotate the swimming pool", "How many degrees".split()[1])
        chat.done("90")
        self.assertAlmostEqual(math.degrees(chat.only()["angle"] - before), 90, places=4)
        chat.done("rotate it 90 degrees clockwise")
        self.assertAlmostEqual(chat.only()["angle"], before, places=4)
        chat.asked("turn it", "degrees")
        chat.asked("clockwise", "degrees")
        chat.done("45")
        self.assertAlmostEqual(math.degrees(before - chat.only()["angle"]), 45, places=4)
        chat.check_geometry()
        self.assertEqual(chat.model_calls, 0)

    def test_a_new_request_drops_the_question_and_a_stale_number_does_nothing(self):
        chat = self.chat()
        chat.asked("create a swimming pool", "Which plot")
        chat.done("add a garden on plot 1")
        chat.say("2")
        self.assertEqual(chat.objects("swimming_pool"), [])
        self.assertEqual(chat.model_calls, 1)

    def test_cancel(self):
        chat = self.chat()
        chat.asked("create a swimming pool", "Which plot")
        chat.asked("never mind", "Cancelled")
        chat.say("plot 2")
        self.assertEqual(chat.objects(), [])

    def test_question_expires(self):
        chat = self.chat()
        with mock.patch("time.monotonic", return_value=1000.0):
            chat.asked("create a swimming pool", "Which plot")
        with mock.patch("time.monotonic", return_value=1000.0 + memory.TTL + 1):
            chat.say("plot 2")
        self.assertEqual(chat.objects(), [])

    def test_questions_never_cross_projects_sessions_or_layouts(self):
        for change in ({"project_id": "other"}, {"session_id": "other"},
                       {"plot_geometry": [plot(2, 500)]}):
            with self.subTest(change=list(change)):
                memory.clear()
                chat = self.chat(project_id="first")
                chat.asked("create a swimming pool", "Which plot")
                chat.context.update(change)
                chat.say("plot 2")
                self.assertEqual(chat.objects(), [])

    def test_yes_completes_a_confirmation(self):
        chat = Chat(self)  # this viewer hides its preview house once anything is added
        chat.asked("add a swimming pool on plot 2", "preview")
        self.assertEqual(chat.objects(), [])
        chat.done("yes")
        self.assertEqual(chat.only()["plot_no"], 2)

    def test_custom_shapes_warn_too_and_the_model_cannot_confirm_for_the_user(self):
        chat = Chat(self)
        part = {"shape": "box", "size": [1, 1, 1], "offset": [0, 0, 0]}
        chat.asked("a b c", "preview", [{"type": "create_object", "plot_no": 2, "name": "Gazebo", "parts": [part],
                                         "confirmed": True}])
        chat.done("yes")
        chat.context["generated_objects"] = []
        chat.asked("d e f", "preview", [{"type": "add_component", "component": "tree", "plot_no": 1,
                                         "confirmed": True}])

    def test_house_instead_of_a_bare_pool(self):
        chat = Chat(self)
        chat.asked("add a swimming pool on plot 2", "preview")
        chat.done("house")
        house = chat.only("house")
        self.assertIn("pool", house["spec"]["features"])
        self.assertIn("water", {p["material"] for p in house["parts"]})

    def test_choosing_between_two_objects(self):
        chat = self.chat()
        chat.done("add a pool on plot 1")
        chat.done("add a pool on plot 2")
        first = chat.only(plot_no=1)["angle"]
        chat.asked("rotate the pool", "Which one")
        chat.asked("the second one", "degrees")
        chat.done("90")
        self.assertEqual(chat.only(plot_no=1)["angle"], first)
        self.assertNotEqual(chat.only(plot_no=2)["angle"], first)
        chat.done("delete it")
        self.assertEqual([o["plot_no"] for o in chat.objects()], [1])

    def test_pronouns_follow_the_latest_object(self):
        chat = self.chat()
        chat.done("add a pool on plot 1")
        chat.done("add a water tank on plot 2")
        chat.asked("change its colour", "Which colour")
        chat.done("red")
        self.assertEqual(chat.only("water_tank")["color"], "#c8372d")
        self.assertNotIn("color", chat.only("swimming_pool"))
        before = chat.only("water_tank")["width_m"]
        chat.done("make it bigger")
        self.assertGreater(chat.only("water_tank")["width_m"], before)
        self.assertEqual(chat.only("water_tank")["color"], "#c8372d")


class RelationshipTests(Base):
    def test_house_and_pool_share_a_plot_in_either_order(self):
        for steps in (("add a pool on plot 1", "build a house on plot 1"),
                      ("build a house on plot 1", "add a pool on plot 1")):
            with self.subTest(steps):
                chat = self.chat()
                for step in steps:
                    chat.done(step)
                house = chat.only("house")
                self.assertTrue(chat.objects("swimming_pool") or "pool" in house["spec"]["features"])
                chat.check_geometry()

    def test_pool_added_to_a_building_keeps_the_building(self):
        chat = self.chat()
        chat.done("build a house on plot 2")
        house = chat.only()
        chat.done("add a swimming pool on plot 2")
        self.assertEqual(chat.only()["id"], house["id"])
        self.assertEqual(chat.only()["spec"]["features"], ["pool"])
        chat.done("remove the swimming pool")
        self.assertEqual((chat.only()["id"], chat.only()["spec"]["features"]), (house["id"], []))

    def test_pool_on_the_building_asks_roof_or_ground(self):
        chat = self.chat()
        chat.done("build a house on plot 2")
        chat.asked("add a swimming pool on the building in plot 2", "roof")
        chat.asked("roof", "flat roof")
        chat.done("yes")
        spec = chat.only()["spec"]
        self.assertEqual((spec["roof"], spec["features"]), ("flat", ["roof_pool"]))
        water = [p for p in chat.only()["parts"] if p["material"] == "water"]
        self.assertGreaterEqual(water[0]["offset"][2], spec["floors"] * spec["floor_height_m"])
        chat.check_geometry()

    def test_several_compatible_objects_until_there_is_no_room(self):
        chat = self.chat()
        for thing in ("pool", "garden", "parking space", "tree", "water tank", "compound wall"):
            chat.done(f"add a {thing} on plot 1")
        self.assertEqual(len(chat.objects(plot_no=1)), 6)
        chat.check_geometry()
        results = [chat.say("add a garage on plot 1") for _ in range(12)]
        self.assertIn("no free space", results[-1]["reply"])
        chat.check_geometry()

    def test_kinds_are_not_assumed_to_be_buildings(self):
        for name, kind in (("Swimming Pool", "swimming_pool"), ("Pool house", "swimming_pool"), ("Gazebo", "custom"),
                           ("Modern villa", "villa"), ("Boundary fence", "compound_wall")):
            self.assertEqual(entities.classify({"name": name}), kind, name)
        chat = self.chat()
        chat.done("add a pool on plot 1")
        self.assertFalse(entities.is_building(chat.only()))
        pool = chat.only()
        self.assertEqual((pool["kind"], pool["source"]), ("swimming_pool", "library"))
        for key in ("id", "plot_no", "x", "y", "angle", "width_m", "depth_m", "height_m", "elevation_m"):
            self.assertIn(key, pool)

    def test_move_copy_and_another(self):
        chat = self.chat()
        chat.done("build a house on plot 1")
        chat.done("add a tree on plot 2")
        tree = chat.only("tree")
        chat.done("move the tree to plot 3")
        self.assertEqual((chat.only("tree")["id"], chat.only("tree")["plot_no"]), (tree["id"], 3))
        y = chat.only("tree")["y"]
        chat.done("move it 1 m south") if y > 2 else chat.done("move it 1 m north")
        self.assertAlmostEqual(abs(chat.only("tree")["y"] - y), 1, places=4)
        chat.asked("move it 90 m east", "off the plot")
        chat.asked("move it", "Where")
        chat.done("plot 2")
        chat.done("copy it")
        self.assertEqual(len(chat.objects("tree", 2)), 2)
        chat.check_geometry()

    def test_model_drawn_pool_is_replaced_by_the_standard_design(self):
        slab = {"shape": "box", "size": [4, 3, 0.3], "offset": [0, 0, 0]}
        chat = self.chat()
        chat.done("please give plot 2 somewhere to swim",
                  [{"type": "create_object", "plot_no": 2, "name": "Swimming pool", "parts": [slab]}])
        self.assertEqual(chat.only()["source"], "library")
        self.assertGreater(len(chat.only()["parts"]), 8)

    def test_an_existing_model_drawn_pool_can_be_improved(self):
        chat = self.chat()
        chat.context["generated_objects"] = [{"id": "old", "name": "Swimming pool", "plot_no": 1, "x": 16.5, "y": 6.0,
                                              "angle": 0.0, "parts": [{"shape": "box", "size": [4, 3, 0.3],
                                                                       "offset": [0, 0, 0], "color": "#0000ff"}]}]
        chat.done("the pool doesn't look like a swimming pool")
        self.assertEqual((chat.only()["id"], chat.only()["source"]), ("old", "library"))
        chat.asked("it still does not look good", "what should be different")

    def test_model_cannot_place_objects_or_set_their_identity(self):
        chat = self.chat()
        chat.done("x y z", [{"type": "add_component", "component": "tree", "plot_no": 1}])
        chat.done("p q r", [{"type": "create_object", "plot_no": 2, "name": "Gazebo", "_frame": {"x": 999, "y": 0},
                             "_meta": {"kind": "villa"}, "parts": [{"shape": "box", "size": [1, 1, 1],
                                                                    "offset": [0, 0, 0]}]}])
        gazebo = chat.only(plot_no=2)
        self.assertEqual(gazebo["kind"], "custom")
        self.assertLess(gazebo["x"], 100)

    def test_one_object_viewers_are_never_left_half_done(self):
        chat = self.chat()
        chat.done("add a pool on plot 1")
        chat.done("add a pool on plot 2")
        chat.asked("remove all the pools", "one per message")
        chat.context["batch_geometry"] = True
        chat.done("remove all the pools")
        self.assertEqual(chat.objects(), [])


class ParserAndToolTests(Base):
    def test_only_fully_understood_sentences_are_handled_locally(self):
        for text in ("remove plot 5", "make plot 3 a park", "make roads 12 m", "show only 20x30 plots",
                     "build a house with three floors and a big porch on plot 2", "what is a swimming pool",
                     "add a pool and a garden on plot 2", "rotate the pool towards the sunset"):
            with self.subTest(text):
                self.assertIsNone(commands.parse(text, True))
        self.assertEqual(commands.parse("Could you put a 5 x 3 m blue pool on plot 4, please?", False),
                         {"type": "add_component", "component": "swimming_pool", "plot_no": 4,
                          "width_m": 5.0, "depth_m": 3.0, "color": "blue"})

    def test_removing_a_preview_house_is_still_a_layout_request(self):
        chat = self.chat()
        chat.done("add a tree on plot 1")
        chat.done("remove the house on plot 2", [{"type": "plot", "no": 2, "to": "empty"}])
        self.assertEqual(chat.model_calls, 1)

    def test_asking_for_an_object_never_changes_the_land_use(self):
        chat = self.chat()
        repurpose = [{"type": "plot", "no": 2, "to": "amenity"}]
        chat.asked("plot 2 needs a gazebo", "Nothing was changed", repurpose)
        self.assertEqual(chat.say("make plot 2 an amenity", repurpose)["actions"], repurpose)
        for text in ("somewhere to swim at plot 2", "plot 2 needs a gazebo"):
            self.assertTrue({"objects", "custom"} <= set(tools.groups_for(text)), text)

    def test_here_means_the_selected_plot(self):
        chat = self.chat(selected_plot=2)
        chat.done("add a pool here")
        self.assertEqual(chat.only()["plot_no"], 2)

    def test_bad_operations_change_nothing(self):
        chat = self.chat()
        chat.done("add a pool on plot 1")
        for found in ({"type": "add_component", "component": "helipad", "plot_no": 1},
                      {"type": "add_component", "component": "tree", "plot_no": 99},
                      {"type": "edit_object", "op": "explode"},
                      {"type": "edit_object", "op": "rotate", "degrees": "ninety"},
                      {"type": "edit_object", "op": "delete", "target": {"kind": "garage"}},
                      {"type": "edit_object", "op": "recolor", "color": "shiny"},
                      {"type": "edit_object", "op": "rotate", "speed": 4}):
            with self.subTest(found=found):
                self.assertEqual(chat.say("zzz", [found])["actions"], [])

    def test_every_tool_is_described_and_prompts_stay_selective(self):
        everything = "".join(tools.GROUPS.values())
        for name, tool in tools.TOOLS.items():
            self.assertIn(tool.group, tools.GROUPS)
            if name != "filter_plots_by_size":  # accepted, but the model is told to use query_plots
                self.assertIn(f'"{name}"', everything.replace('{"type":"update_object"', '"update_object"'), name)
        full = len(tools.system_prompt("flurble"))
        self.assertLess(len(tools.system_prompt("show only the large ones")), 0.6 * full)
        self.assertEqual(tools.groups_for("flurble"), list(tools.GROUPS))
        self.assertIn("objects", tools.groups_for("add a swimming pool"))
        self.assertIn("objects", tools.groups_for("90", [{"from": "ai", "text": "Rotate the pool by how much?"}]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
