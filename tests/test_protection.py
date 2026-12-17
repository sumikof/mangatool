from pathlib import Path
import tempfile
import unittest

from PIL import Image
from mangaforge.core import Project, MangaError, init_project, file_digest
from mangaforge.render import render


class Protection(unittest.TestCase):
    def test_replace_and_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            init_project(root, "試験")
            project = Project(root)
            src = root / "example.png"
            Image.new("RGB", (80, 80), "white").save(src)
            job = project.jobs()["jobs"][0]
            args = (job["page_id"], job["panel_id"], src, job["job_hash"])
            project.attach(*args)
            self.assertIn("ASSET_UPSCALE", {i["code"] for i in project.validate()["issues"]})
            sha = file_digest(root / job["asset_path"])
            Image.new("RGB", (80, 80), "black").save(src)
            with self.assertRaises(MangaError):
                project.attach(*args)
            project.attach(*args, replace_sha256=sha)
            self.assertEqual(file_digest(next(root.glob("history/*/*/*.png"))), sha)
            with self.assertRaises(MangaError):
                project.attach(*args, replace_sha256=sha)
            preview = render(project, draft=True, preview=True)
            self.assertTrue((root / preview["pages"][0]["path"]).exists())
            self.assertFalse((root / "output/p001.png").exists())
