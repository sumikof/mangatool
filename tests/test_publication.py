import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from mangaforge.core import Project, MangaError, init_project, atomic_json, file_digest
from mangaforge.publication import publish
from mangaforge.review import review


class PublicationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        init_project(root, "Proof")
        data = Project(root).data
        data["canvas"].update(width=600, height=800, dpi=254)
        atomic_json(root / "project.json", data)
        project = Project(root)
        for pid, color in (("p001", "red"), ("p002", "blue"), ("p003", "green")):
            page = {"id": pid, "panels": [{
                "id": "a", "order": 1, "rect": [0, 0, 1, 1], "border": False, "overlays": [],
                "art": {"scene": "sky", "composition": color, "shot": "wide", "characters": []},
            }]}
            revision = project.snapshot(pid)["revision"] if pid in project.pages else None
            project.put_page(page, revision)
            image = root / f"{pid}.png"
            Image.new("RGB", (600, 800), color).save(image)
            project.attach(pid, "a", image, project.jobs(pid)["jobs"][0]["job_hash"])
        (root / "source.md").write_text("夕刻から夜へ", encoding="utf-8")
        self.project = project

    def test_review_print_and_invalidation(self):
        project = self.project
        with self.assertRaises(MangaError):
            publish(project)
        for pid in list(project.pages):
            review(project, pid, "approve", review(project, pid)["revision"], reviewer="test")
        result = publish(project)
        pdf = self.root / result["pdf"]
        body = pdf.read_bytes()
        self.assertEqual(body.count(b"/TrimBox "), 3)
        self.assertEqual(body.count(b"/BleedBox "), 3)
        self.assertIn(b"/Direction /R2L", body)
        start = int(body.split(b"startxref\n")[-1].splitlines()[0])
        self.assertEqual(body[start:start + 4], b"xref")
        with Image.open(self.root / result["pages"][0]["sheet"]) as sheet:
            self.assertEqual(sheet.size, (760, 960))
            self.assertEqual(sheet.getpixel((50, 50)), (255, 0, 0))
            self.assertEqual(sheet.getpixel((80, 3)), (0, 0, 0))
        with Image.open(self.root / result["spreads"][0]) as spread:
            self.assertEqual(spread.getpixel((10, 20)), (0, 0, 255))
            self.assertEqual(spread.getpixel((610, 20)), (255, 0, 0))
        with Image.open(self.root / result["spreads"][1]) as spread:
            self.assertEqual(spread.getpixel((10, 20)), (255, 255, 255))
        tree = ET.parse(self.root / result["pages"][0]["svg"])
        self.assertEqual([e.get("id") for e in tree.findall("{*}g")],
                         [layer["kind"] for layer in result["pages"][0]["layers"]])
        original = file_digest(pdf)
        publish(project)
        self.assertEqual(original, file_digest(pdf))
        (self.root / "source.md").write_text("revised", encoding="utf-8")
        with self.assertRaises(MangaError):
            publish(project)
        self.assertEqual(original, file_digest(pdf))

    def test_failure_does_not_replace_previous_publication_or_proofs(self):
        project = self.project
        for pid in list(project.pages):
            review(project, pid, "approve", review(project, pid)["revision"], reviewer="test")
        proof = self.root / "output/p001.png"
        proof.write_bytes(b"prior working proof")
        result = publish(project)
        self.assertEqual(proof.read_bytes(), b"prior working proof")
        self.assertIn(result["edition"], result["pages"][0]["path"])
        output = self.root / "output/print"

        def snapshot():
            return {p: file_digest(p) for p in output.rglob("*") if p.is_file()}

        before = snapshot()
        with patch("mangaforge.publication._pdf", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                publish(project, bleed_mm=6)
        self.assertEqual(snapshot(), before)

    def test_low_resolution_blocks_approved_publication(self):
        project = self.project
        source = self.root / "small.png"
        Image.new("RGB", (599, 800), "red").save(source)
        job = project.jobs("p001", all_jobs=True)["jobs"][0]
        project.attach("p001", "a", source, job["job_hash"], job["asset_sha256"])
        for pid in list(project.pages):
            review(project, pid, "approve", review(project, pid)["revision"], reviewer="test")
        with self.assertRaises(MangaError) as error:
            publish(project)
        self.assertEqual(error.exception.issues[0]["code"], "ASSET_UPSCALE")
        self.assertFalse((self.root / "output/print/manifest.json").exists())

    def test_bad_dimensions(self):
        for invalid in (False, -1, float("nan"), 21, "3"):
            with self.assertRaisesRegex(MangaError, "bleed_mm"):
                publish(self.project, invalid)
