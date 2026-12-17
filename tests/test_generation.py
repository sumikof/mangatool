import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from mangaforge.core import MangaError, Project, init_project
from mangaforge.generation import generation


class GenerationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        init_project(self.root, "候補")
        self.project = Project(self.root)
        self.target = dict(page_id="p001", panel_id="a",
                           expected_hash=self.project.jobs()["jobs"][0]["job_hash"])
        self.request = dict(action="generate", targets=[self.target] * 2, budget_cents=10, unit_cents=5)
        self.source = self.root / "source.png"
        Image.new("RGB", (64, 64), "black").save(self.source)

    def test_operator_cap(self):
        with patch.dict(os.environ, MANGAFORGE_MAX_CENTS="8", MANGAFORGE_MIN_UNIT_CENTS="9"):
            plan = generation(self.project, dict(self.request, dry_run=True))
            self.assertFalse(plan["within_budget"])
            self.assertEqual(plan["reserve_cents"], 9)

    def test_external(self):
        req = dict(action="register", source="source.png", **self.target)
        item = generation(self.project, req)
        self.assertEqual(item, generation(self.project, req))
        self.assertEqual(self.project.jobs()["count"], 4)
        promote = dict(action="promote", candidate_id=item["candidate_id"])
        with self.assertRaises(MangaError):
            generation(self.project, dict(promote, dry_run=True))
        self.assertEqual(self.project.jobs()["count"], 4)
        generation(self.project, promote)
        self.assertEqual(self.project.jobs()["count"], 3)
        with self.assertRaises(MangaError):
            generation(self.project, promote)
        (self.root / item["path"]).write_bytes(b"broken")
        with self.assertRaisesRegex(MangaError, "changed"):
            generation(self.project, promote)

    @patch("mangaforge.generation.HTTPSConnection")
    def test_budget_cache_retry(self, connection):
        self.assertEqual(generation(self.project, dict(self.request, dry_run=True))["requests"], 1)
        with patch.dict(os.environ, MANGAFORGE_ALLOW_PAID="0"):
            with self.assertRaisesRegex(MangaError, "disabled"):
                generation(self.project, self.request)
        with patch.dict(os.environ, MANGAFORGE_ALLOW_PAID="1", OPENAI_API_KEY="test"):
            for options in (dict(retries=2), dict(dryRun=True), dict(unit_cents=True)):
                with self.assertRaises(MangaError):
                    generation(self.project, dict(self.request, **options))
            connection.assert_not_called()
            response = connection.return_value.getresponse.return_value
            response.read.return_value = json.dumps({"data": [
                {"b64_json": base64.b64encode(self.source.read_bytes()).decode()}]})
            response.status = 429
            with patch("mangaforge.generation.time.sleep", side_effect=lambda _: setattr(response, "status", 200)):
                result = generation(self.project, dict(self.request, retries=1))
            self.assertTrue(result["ok"])
            self.assertEqual(result["spent_cents"], 10)
            self.assertEqual(generation(self.project, self.request)["requests"], 0)
            self.assertEqual(connection.call_count, 2)
            with self.assertRaisesRegex(MangaError, "budget"):
                generation(self.project, dict(self.request, variant=1))

    @patch("mangaforge.generation.HTTPSConnection")
    def test_edit_failure_redaction(self, connection):
        from mangaforge.core import atomic_json
        self.project.data["style"]["references"] = ["source.png"]
        atomic_json(self.root / "project.json", self.project.data)
        self.request["targets"] = [
            dict(page_id="p001", panel_id=j["panel_id"], expected_hash=j["job_hash"])
            for j in self.project.jobs()["jobs"][:2]
        ]
        connection.return_value.getresponse.side_effect = OSError("sensitive detail")
        with patch.dict(os.environ, MANGAFORGE_ALLOW_PAID="1", OPENAI_API_KEY="test"):
            result = generation(self.project, dict(self.request, workers=2))
        self.assertFalse(result["ok"])
        self.assertEqual(result["spent_cents"], 10)
        self.assertEqual(len(result["errors"]), 2)
        self.assertNotIn("sensitive detail", (self.root / "generation.json").read_text())
        for call in connection.return_value.request.call_args_list:
            self.assertEqual(call.args[1], "/v1/images/edits")
            self.assertIn(b'name="image[]"', call.args[2])
