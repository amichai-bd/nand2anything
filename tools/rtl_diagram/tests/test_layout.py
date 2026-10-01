import math
import unittest

from support import TempRepo
import diagram_elaborate as elaborate
import diagram_layout as layout_mod
import diagram_model as model_mod

SCALING = {"min_area_px2": 2400, "max_area_px2": 33600, "loc_scale": 600, "aspect_ratio": 2.0}


def synthetic_model(shape: list[tuple[int | None, int]]) -> dict:
    """Build a minimal model from (parent, loc) tuples; instance i's module is m<i>."""
    instances = []
    modules = {}
    for index, (parent, loc) in enumerate(shape):
        path = f"n{index}" if parent is None else f"{instances[parent]['path']}.n{index}"
        instances.append({"id": index, "path": path, "name": f"n{index}", "module": f"m{index}", "parent": parent, "children": [], "nets": [], "gen_scope": ""})
        modules[f"m{index}"] = {"loc": loc}
        if parent is not None:
            instances[parent]["children"].append(index)
    return {"instances": instances, "modules": modules}


class BoxSizeTests(unittest.TestCase):
    def test_area_monotonic_and_bounded(self) -> None:
        previous = 0.0
        for loc in (0, 1, 3, 10, 50, 100, 300, 600, 1000, 5000, 100000):
            width, height = layout_mod.box_size(loc, SCALING)
            area = width * height
            self.assertGreaterEqual(area, SCALING["min_area_px2"] - 1)
            self.assertLessEqual(area, SCALING["max_area_px2"] + 1)
            self.assertGreaterEqual(area, previous - 1e-6)
            self.assertAlmostEqual(width / height, SCALING["aspect_ratio"], places=1)
            previous = area
        tiny_w, tiny_h = layout_mod.box_size(1, SCALING)
        self.assertGreater(tiny_h, 30, "tiny modules stay clickable")
        huge_w, _ = layout_mod.box_size(10**6, SCALING)
        self.assertLess(huge_w, 300, "large modules do not overwhelm")

    def test_formula_matches_documented_definition(self) -> None:
        loc = 250
        expected_area = 2400 + (33600 - 2400) * (1 - math.exp(-loc / 600))
        width, height = layout_mod.box_size(loc, SCALING)
        self.assertAlmostEqual(width * height, expected_area, delta=1.0)


class LayoutTests(unittest.TestCase):
    def _check(self, model: dict) -> dict:
        result = layout_mod.layout(model, SCALING, 4)
        self.assertEqual(layout_mod.overlaps(result), [])
        for inst in model["instances"]:
            node = result["nodes"][str(inst["id"])]
            self.assertGreaterEqual(node["x"], 0)
            self.assertGreaterEqual(node["y"], 0)
            if inst["parent"] is not None:
                parent = result["nodes"][str(inst["parent"])]
                self.assertGreater(node["y"], parent["y"] + parent["h"], "children are drawn below their parent")
        return result

    def test_small_deep_wide_and_repeated_hierarchies(self) -> None:
        self._check(synthetic_model([(None, 10)]))
        chain = [(None, 500)] + [(i, 40 + 30 * i) for i in range(12)]
        deep = self._check(synthetic_model(chain))
        self.assertEqual(len(deep["rows"]), 13)
        wide = [(None, 2000)] + [(0, 5 + 40 * (i % 7)) for i in range(60)]
        self._check(synthetic_model(wide))
        repeated = [(None, 300)] + [(0, 120)] * 8 + [(1, 20), (1, 20), (2, 20), (2, 20)]
        result = self._check(synthetic_model(repeated))
        sizes = {(result["nodes"][str(i)]["w"], result["nodes"][str(i)]["h"]) for i in range(1, 9)}
        self.assertEqual(len(sizes), 1, "repeated instances of one module share one box size")

    def test_deterministic_output(self) -> None:
        model = synthetic_model([(None, 100)] + [(0, 50 * i) for i in range(1, 10)] + [(3, 10), (3, 400)])
        first = layout_mod.layout(model, SCALING, 4)
        second = layout_mod.layout(model, SCALING, 4)
        self.assertEqual(first, second)

    def test_sibling_ordering_follows_shared_nets(self) -> None:
        model = synthetic_model([(None, 100), (0, 50), (0, 50), (0, 50), (0, 50)])
        model["instances"][1]["nets"] = ["a"]
        model["instances"][2]["nets"] = ["b"]
        model["instances"][3]["nets"] = ["a"]
        model["instances"][4]["nets"] = ["b", "clk"]
        for inst in model["instances"][1:]:
            inst["nets"].append("clk")  # touches every sibling -> ignored
        links = layout_mod.sibling_links(model["instances"], 3)
        self.assertEqual(links, [(1, 3, 1), (2, 4, 1)])
        order = layout_mod.layout(model, SCALING, 3)["order"]["0"]
        self.assertEqual(abs(order.index(1) - order.index(3)), 1, "net-sharing siblings are adjacent")
        self.assertEqual(abs(order.index(2) - order.index(4)), 1)

    def test_fixture_layout_has_no_overlaps(self) -> None:
        repo = TempRepo()
        try:
            cfg = repo.load_config()
            project = cfg.project("demo")
            profile = project.profiles[0]
            elaboration = elaborate.elaborate(profile, str(repo.fake_verilator), repo.root / "workdir" / "v", repo.root)
            model = model_mod.build_profile_model(cfg, project, profile, elaboration, repo.root, {})
            result = self._check(model)
            self.assertEqual(len(result["nodes"]), 16)
            by_path = {inst["path"]: inst["id"] for inst in model["instances"]}
            rows = {float(v["top"]): int(k) for k, v in result["rows"].items()}
            for path, parent in (("top.g_rep[1].u_l", "top"), ("top.g_std.u_std", "top"), ("top.g_std.u_std.u_a", "top.g_std.u_std")):
                child_row = rows[result["nodes"][str(by_path[path])]["y"]]
                parent_row = rows[result["nodes"][str(by_path[parent])]["y"]]
                self.assertEqual(child_row, parent_row + 1, f"{path} must sit one row below {parent}")
            self.assertEqual(len(result["rows"]), 3, "rows equal parent-edge depth levels, not dotted path segments")
            self.assertTrue(any(count >= 1 for _, _, count in result["sibling_links"]))
        finally:
            repo.cleanup()


if __name__ == "__main__":
    unittest.main()
