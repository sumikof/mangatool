import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image

from mangaforge.context import scene_states, continuity_errors
from mangaforge.core import init_project, Project, MangaError, schema_errors
from mangaforge.effects import ink_effects
from mangaforge.render import render


class ProductionTest(unittest.TestCase):
    def test_cross_episode(self):
        story = {"scenes": {
            "past": {"episode_id": "one", "location_id": "inn", "states": {
                "hero": {"props": ["knife"], "injuries": "scar", "emotion": "fear"}}},
            "now": {"episode_id": "two", "location_id": "road", "inherits": "past",
                    "states": {"hero": {"props": [], "emotion": "calm"}}}}}
        self.assertEqual(scene_states(story, "now")["hero"],
                         {"props": [], "injuries": "scar", "emotion": "calm"})
        story["scenes"]["past"]["inherits"] = "now"
        with self.assertRaisesRegex(MangaError, "Cycle"):
            scene_states(story, "now")
        self.assertIn("SCENE_INHERITANCE", {i["code"] for i in continuity_errors({"continuity": story})})

    def test_mask(self):
        mask = Image.new("L", (250, 200), 255)
        mask.paste(0, (0, 0, 125, 200))
        for kind in ["speed", "focus", "tone"]:
            layer = ink_effects(mask, [{"kind": kind}])
            self.assertGreaterEqual(layer.getbbox()[0], 125)
            self.assertEqual(layer.tobytes(), ink_effects(mask, [{"kind": kind}]).tobytes())

    def test_effects_reuse_and_integer_offsets(self):
        with TemporaryDirectory() as work:
            init_project(Path(work), "効果")
            p = Project(work)
            jobs = p.jobs()
            snapshot = p.snapshot("p001")
            page = snapshot["page"]
            page["panels"][0]["effects"] = [{"kind": "focus", "center": [.6, .4]}]
            p.put_page(page, snapshot["revision"])
            self.assertEqual(p.jobs(), jobs)
            self.assertEqual(render(p, draft=True, layers=True)["pages"][0]["layers"][1]["kind"], "effects")
            page["panels"][1]["overlays"][0]["annotations"] = [
                {"kind": "ruby", "start": 0.0, "base": "刀", "reading": "かたな"}]
            self.assertTrue(schema_errors(page, "page.schema.json", "p001"))
