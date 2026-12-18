"""Editorial notes and off-screen dialogue must not recast the illustration."""
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mangaforge.core import MangaError, Project, init_project, schema_errors
from mangaforge.operations import patch_page, production_status


class DirectionTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        init_project(self.root, "間")
        self.project = Project(self.root)
        self.page = self.project.pages["p001"]

    def patch(self, *edits):
        return patch_page(self.project, "p001", list(edits),
                          self.project.snapshot("p001")["revision"])

    def job(self):
        return self.project.jobs("p001", all_jobs=True)["jobs"][1]

    def test_editorial_changes_preserve_asset(self):
        job = self.job()
        source = self.root / "panel.png"
        Image.new("RGB", (800, 800), "white").save(source)
        self.project.attach("p001", "b", source, job["job_hash"])
        result = self.patch(
            {"panel_id": "b", "set": {"direction": {"purpose": "結末を伏せる"}}},
            {"panel_id": "b", "overlay_id": "s1", "set": {
                "speaker": "traveler", "text": "通してくれ。", "direction": "vertical"}},
        )
        self.assertEqual(result["changed_panels"], ["b"])
        self.assertEqual(result["art_changed"], [])
        self.assertEqual(self.job()["status"], "ready")
        self.assertEqual(self.job()["prompt"], job["prompt"])
        self.assertEqual(production_status(self.project, query="結末")["count"], 1)
        # The speaker's voice is heard, but only the guard is seen.
        items = production_status(self.project, query="traveler")["pages"][0]["panels"]
        self.assertIn("b", [i["panel_id"] for i in items])
        shown = production_status(self.project, character="traveler")["pages"][0]["panels"]
        self.assertNotIn("b", [i["panel_id"] for i in shown])

    def test_visual_changes_and_partial_note(self):
        direction = {"density": "sparse", "acting": "袖を引く", "eyeline": "戸口へ", "omit": "木目"}
        result = self.patch({"panel_id": "b", "set": {"direction": direction}})
        self.assertEqual(result["art_changed"], ["b"])
        prompt = self.job()["prompt"]
        self.assertIn("negative space", prompt.split("DETAIL: ")[1])
        for key in ("acting", "eyeline", "omit"):
            self.assertIn(direction[key], prompt)
        result = self.patch({"panel_id": "b", "set": {"direction": {"purpose": "沈黙"}}})
        self.assertEqual(result["art_changed"], [])
        self.assertEqual(self.job()["prompt"], prompt)
        result = self.patch({"panel_id": "b", "set": {"direction": {"density": "dense"}}})
        self.assertEqual(result["art_changed"], ["b"])

    def test_bad_metadata_rejected(self):
        with self.assertRaises(MangaError) as error:
            self.patch({"panel_id": "b", "overlay_id": "s1", "set": {"speaker": "stranger"}})
        self.assertIn("UNKNOWN_SPEAKER", {issue["code"] for issue in error.exception.issues})
        saved = Project(self.root).pages["p001"]["panels"][1]["overlays"][0]
        self.assertNotIn("speaker", saved)
        panel = self.page["panels"][0]
        panel["overlays"][0]["speaker"] = "traveler"  # caption
        self.assertTrue(schema_errors(self.page, "page.schema.json", "p001"))
        del panel["overlays"][0]["speaker"]
        for direction in ({"acting": "  "}, {"density": "heavy"}, {"unknown": 1}, {}):
            panel["direction"] = direction
            self.assertTrue(schema_errors(self.page, "page.schema.json", "p001"))
