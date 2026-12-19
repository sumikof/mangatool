from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageChops

from mangaforge.core import MangaError, Project, file_digest, init_project
from mangaforge.generation import generation
from mangaforge.render import render
from mangaforge.review import review


class CompareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        init_project(self.root, "候補を仮合成")
        self.p = Project(self.root)
        snapshot = self.p.snapshot()
        snapshot["project"]["canvas"].update(width=640, height=900)
        self.p.put_project(snapshot["project"], snapshot["revision"])
        self.jobs = self.p.jobs()["jobs"]
        self.incoming = self.root / "incoming.png"
        Image.new("RGB", (640, 380), "red").save(self.incoming)
        self.item = generation(self.p, dict(action="register", page_id="p001", panel_id="a",
                                           source=self.incoming.name, expected_hash=self.jobs[0]["job_hash"]))
        self.req = dict(action="compare", candidate_id=self.item["candidate_id"])

    def test_approved_page_stays_intact(self):
        original = self.root / "original.png"
        Image.new("RGB", (640, 380), "blue").save(original)
        for job in self.jobs:
            self.p.attach("p001", job["panel_id"], original, job["job_hash"])
        (self.root / "source.md").write_text("関所で立ち止まる", encoding="utf-8")
        state = review(self.p, "p001")
        review(self.p, "p001", "approve", state["revision"], reviewer="tester")
        proof = render(self.p, "p001", layers=True)
        before = {p: file_digest(p) for p in self.root.rglob("*") if p.is_file()}

        pair = generation(self.p, self.req)
        path = self.root / pair["path"]
        self.assertEqual(pair["current_status"], "ready")
        self.assertEqual(pair["current_sha256"], file_digest(self.root / self.jobs[0]["asset_path"]))
        self.assertEqual(generation(self.p, self.req), pair)
        self.assertTrue(review(self.p, "p001")["approved"])
        self.assertEqual({p: file_digest(p) for p in self.root.rglob("*") if p.is_file() and p != path},
                         before)
        with Image.open(path) as sheet, Image.open(self.root / proof["pages"][0]["path"]) as expected:
            w, h = expected.size
            current = sheet.crop((0, 0, w, h))
            candidate = sheet.crop((sheet.width-w, 0, sheet.width, h))
            self.assertEqual(current.tobytes(), expected.tobytes())
            self.assertEqual(candidate.getpixel((w//2, h//5)), (255, 0, 0))
            self.assertEqual(current.getpixel((w//2, h//5)), (0, 0, 255))
            # Only the artwork of panel a may differ.
            self.assertIsNone(ImageChops.difference(current, candidate).crop((0, 330, w, h)).getbbox())

    def test_unfinished_page_and_stale_guard(self):
        pair = generation(self.p, self.req)
        self.assertEqual(pair["current_status"], "missing")
        self.assertIsNone(pair["current_sha256"])
        self.assertTrue((self.root / pair["path"]).exists())
        self.assertEqual(self.p.jobs()["count"], 4)
        snap = self.p.snapshot("p001")
        snap["page"]["panels"][0]["art"]["shot"] = "望遠"
        self.p.put_page(snap["page"], snap["revision"])
        with self.assertRaisesRegex(MangaError, "Job changed"):
            generation(self.p, self.req)

    def test_candidate_resolution_is_diagnosed_before_promotion(self):
        Image.new("RGB", (40, 40)).save(self.incoming)
        item = generation(self.p, dict(action="register", page_id="p001", panel_id="a",
                          source=self.incoming.name, expected_hash=self.jobs[0]["job_hash"]))
        pair = generation(self.p, dict(self.req, candidate_id=item["candidate_id"]))
        def codes(key):
            return [i["code"] for i in pair[key] if i["location"] == "p001/a"]
        self.assertEqual(codes("issues"), ["ASSET_MISSING"])
        self.assertEqual(codes("candidate_issues"), ["ASSET_UPSCALE"])
        self.assertEqual(self.p.jobs()["count"], 4)

    def test_corrupt_and_invalid_candidates(self):
        with self.assertRaisesRegex(MangaError, "Unknown candidate"):
            generation(self.p, dict(self.req, candidate_id="no_such_id"))
        with self.assertRaisesRegex(MangaError, "Unexpected generation"):
            generation(self.p, dict(self.req, replace_sha256="x"))
        (self.root / self.item["path"]).write_bytes(b"broken")
        with self.assertRaisesRegex(MangaError, "Candidate changed"):
            generation(self.p, self.req)
        self.assertFalse((self.root / "preview").exists())
