import copy
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mangaforge.core import Project, init_project
from mangaforge.render import _break_units, _font, _layout, find_font, inspect_overlay, render


class RenderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        init_project(self.root, "写植検証")
        self.project = Project(self.root)
        self.font_path = find_font(self.project)

    def test_kinsoku_and_explicit_breaks(self):
        self.assertEqual(list(_break_units("甲「『か\u3099』」！？乙")), ["甲", "「『か\u3099』」！？", "乙"])
        for vertical in (True, False):
            with self.subTest(vertical=vertical):
                font = _font(self.font_path, 30, vertical)
                lines = _layout("甲乙丙丁！？\n\n甲乙丙『丁』", font, vertical, 124, 124)[0]
                self.assertEqual(lines, ["甲乙丙", "丁！？", "", "甲乙丙", "『丁』"])

    def test_unbreakable_run_cannot_silently_violate_kinsoku(self):
        for direction in ("vertical", "horizontal"):
            with self.subTest(direction=direction):
                overlay = {"kind": "caption", "text": "甲！？", "rect": [0, 0, 1, 1],
                           "direction": direction, "min_font_scale": 1}
                result = inspect_overlay(overlay, 80, 80, self.font_path, 1250)
                self.assertFalse(result["fits"])
                overlay["min_font_scale"] = .55
                result = inspect_overlay(overlay, 80, 80, self.font_path, 1250)
                self.assertTrue(result["fits"])
                self.assertEqual(result["layout"][0], ["甲！？"])
                self.assertLess(result["font_size"], 30)

    def test_repeated_draft_pdf(self):
        def pdf():
            result = render(self.project, draft=True, pdf=True)
            return (self.root / result["pdf"]).read_bytes()

        first = pdf()
        self.assertNotIn(b"/CreationDate", first)
        self.assertNotIn(b"/ModDate", first)
        self.assertTrue(first == pdf())

    def test_layer_round_trip_and_dialogue_edit(self):
        def layers():
            record = render(self.project, draft=True, layers=True)["pages"][0]
            result = {}
            for entry in record["layers"]:
                with Image.open(self.root / entry["path"]) as im:
                    self.assertAlmostEqual(im.info["dpi"][0], self.project.data["canvas"]["dpi"], places=1)
                    self.assertIsNotNone(im.getbbox())
                    result[entry["kind"]] = im.copy()
            return result

        before = layers()
        self.assertEqual(list(before), ["art", "frames", "balloons", "text"])
        canvas = self.project.data["canvas"]
        page = Image.new("RGBA", (canvas["width"], canvas["height"]), canvas.get("paper", "#ffffff"))
        for layer in before.values():
            page.alpha_composite(layer)
        with Image.open(self.root / "output/p001.png") as exported:
            self.assertTrue(page.convert("RGB").tobytes() == exported.tobytes())
        with Image.open(self.root / "output/p001.overlays.png") as exported:
            self.assertTrue(Image.alpha_composite(before["balloons"], before["text"]).tobytes() == exported.tobytes())

        snapshot = copy.deepcopy(self.project.snapshot("p001"))
        snapshot["page"]["panels"][0]["overlays"][0]["text"] = "その夜。"
        self.project.put_page(snapshot["page"], snapshot["revision"])
        self.project = Project(self.root)
        after = layers()
        self.assertEqual([key for key in before if before[key] != after[key]], ["text"])
