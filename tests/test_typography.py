import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mangaforge.core import Project, MangaError, init_project, schema_errors
from mangaforge.render import _draw_text, find_font, inspect_overlay


class TypographyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        init_project(root, "写植")
        project = Project(root)
        self.page = project.snapshot("p001")["page"]
        self.font = find_font(project)
        self.overlay = self.page["panels"][0]["overlays"][0]
        self.overlay.update(rect=[0,0,1,1], text="江戸12", direction="vertical", annotations=[
            {"kind":"ruby","start":0,"base":"江戸","reading":"えど"},
            {"kind":"tcy","start":2,"base":"12"},
        ])

    def metrics(self):
        return inspect_overlay(self.overlay, 400, 400, self.font, 1250)

    def test_ruby_and_tcy(self):
        self.assertFalse(schema_errors(self.page, "page.schema.json", "page"))
        metrics = self.metrics()
        self.assertEqual(metrics["grid"]["size"], (46,90))
        layer = Image.new("RGBA", (400,400))
        _draw_text(layer, self.overlay, metrics)
        self.assertTrue(layer.crop((208,155,223,215)).getbbox())
        self.assertTrue(layer.crop((177,215,207,245)).getbbox())
        self.assertFalse(layer.crop((208,215,223,245)).getbbox())

    def test_horizontal_spacing_and_empty_lines(self):
        self.overlay["annotations"].pop()
        self.overlay.update(direction="horizontal", text="江戸\n\n門", letter_spacing=.2, line_spacing=.5)
        metrics = self.metrics()
        self.assertEqual(metrics["grid"]["size"], (66,136))
        layer = Image.new("RGBA", (400,400))
        _draw_text(layer, self.overlay, metrics)
        self.assertTrue(layer.crop((167,132,233,147)).getbbox())
        self.assertFalse(layer.crop((167,178,233,237)).getbbox())

    def test_invalid_ranges(self):
        self.overlay["direction"] = "horizontal"
        with self.assertRaisesRegex(MangaError, "vertical"):
            self.metrics()
        self.overlay["text"] = "京都12"
        with self.assertRaisesRegex(MangaError, "stale"):
            self.metrics()
        self.overlay.update(direction="vertical", text="江戸12")
        self.overlay["annotations"].append(self.overlay["annotations"][0])
        with self.assertRaisesRegex(MangaError, "overlapping"):
            self.metrics()
        self.overlay["annotations"][1]["base"] = "十二"
        self.assertTrue(schema_errors(self.page, "page.schema.json", "page"))

    def test_long_reading_overflow(self):
        self.overlay["annotations"][0]["reading"] = "え" * 60
        self.assertFalse(self.metrics()["fits"])
