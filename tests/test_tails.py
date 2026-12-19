from pathlib import Path
import tempfile
import unittest

from mangaforge.core import MangaError, Project, init_project, schema_errors
from mangaforge.operations import patch_page
from mangaforge.render import _shape_mask


class TailTest(unittest.TestCase):
    def setUp(self):
        self.overlay = dict(kind="speech", rect=[.1, .2, .3, .6], tail=[.9, .5],
                            id="s1", text="父ちゃん。")

    def test_direction_tip_and_legacy(self):
        for contour in ("oval", "soft"):
            o = dict(self.overlay, contour=contour)
            straight = _shape_mask(o, 400, 300)
            self.assertEqual(_shape_mask(dict(o, tail_curve=0), 400, 300).tobytes(),
                             straight.tobytes())
            for sign in (-1, 1):
                curved = dict(o, tail_curve=sign * .4)
                mask = _shape_mask(curved, 400, 300)
                self.assertEqual(mask.tobytes(), _shape_mask(curved, 400, 300).tobytes())
                self.assertTrue(mask.getpixel((360, 150)))
                self.assertTrue(mask.getpixel((260, 150 + sign * 40)))
                self.assertFalse(mask.getpixel((260, 150)))
                widths = [sum(mask.crop((x, 0, x+1, 300)).histogram()[1:])
                          for x in (175, 250, 330)]
                self.assertGreater(widths[0], widths[1])
                self.assertGreater(widths[1], widths[2])

    def test_bounds_and_type(self):
        overlay = dict(self.overlay, tail_curve=.5)
        page = dict(id="p", panels=[dict(id="a", order=1, rect=[0, 0, 1, 1],
            overlays=[overlay], art=dict(scene="S", shot="L", composition="A", characters=[]))])
        self.assertFalse(schema_errors(page, "page.schema.json", "p"))
        for key, value in [("tail_curve", -.501), ("tail_curve", .501),
                           ("tail_curve", True), ("kind", "thought"), ("kind", "shout")]:
            old = overlay[key]
            overlay[key] = value
            self.assertTrue(schema_errors(page, "page.schema.json", "p"))
            overlay[key] = old
        del overlay["tail"]
        self.assertTrue(schema_errors(page, "page.schema.json", "p"))

    def test_bend_intersection_rejects_write(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            init_project(root, "渡し")
            project = Project(root)
            revision = project.snapshot("p001")["revision"]
            edits = [
                {"panel_id": "b", "set": {"keep_clear": [
                    {"label": "包み", "rect": [.63, .59, .04, .025]}]}},
                {"panel_id": "b", "overlay_id": "s1", "set": {
                    "rect": self.overlay["rect"], "tail": self.overlay["tail"],
                    "tail_curve": .4}},
            ]
            with self.assertRaises(MangaError) as error:
                patch_page(project, "p001", edits, revision)
            self.assertIn("ART_OCCLUDED", [i["code"] for i in error.exception.issues])
            self.assertEqual(Project(root).snapshot("p001")["revision"], revision)
            edits[1]["set"]["tail_curve"] = -.4
            self.assertEqual(patch_page(project, "p001", edits, revision)["art_changed"], [])
