import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mangaforge.core import MangaError, Project, init_project
from mangaforge.review import review, require_approved


class ReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        init_project(self.root, "関所")
        self.project = Project(self.root)
        self.source = self.root / "source.md"
        self.source.write_text("夜明け前、旅人は関所へ向かった。", encoding="utf-8")
        self.image = self.root / "in.png"
        Image.new("RGB", (100, 100), "white").save(self.image)

    def attach(self):
        for j in self.project.jobs()["jobs"]:
            self.project.attach("p001", j["panel_id"], self.image, j["job_hash"])

    def status(self):
        return review(self.project, "p001")

    def record(self, action, findings=None):
        return review(self.project, "p001", action, self.status()["revision"],
                      reviewer="編集", findings=findings)

    def change_text(self):
        snapshot = self.project.snapshot("p001")
        snapshot["page"]["panels"][1]["overlays"][0]["text"] += "！"
        self.project.put_page(snapshot["page"], snapshot["revision"])

    def test_locks_and_unlock(self):
        with self.assertRaises(MangaError):
            self.record("approve")
        self.attach()
        with self.assertRaises(MangaError):
            require_approved(self.project)
        self.assertTrue(self.record("approve")["approved"])
        require_approved(self.project)
        with self.assertRaisesRegex(MangaError, "locked"):
            self.change_text()
        snap = self.project.snapshot()
        snap["project"]["style"]["positive"] += "!"
        with self.assertRaisesRegex(MangaError, "locked"):
            self.project.put_project(snap["project"], snap["revision"])
        j = self.project.jobs(all_jobs=True)["jobs"][0]
        with self.assertRaisesRegex(MangaError, "locked"):
            self.project.attach("p001", "a", self.image, j["job_hash"], j["asset_sha256"])
        self.assertFalse(self.record("unlock")["locked"])
        self.change_text()
        with self.assertRaises(MangaError):
            require_approved(self.project)
        self.assertEqual(self.project.jobs()["count"], 0)

    def test_external_changes(self):
        self.attach()
        old = self.status()["revision"]
        self.source.write_text("異稿", encoding="utf-8")
        with self.assertRaisesRegex(MangaError, "revision"):
            review(self.project, "p001", "approve", old, reviewer="編集")
        self.record("approve")
        self.source.unlink()
        self.assertFalse(self.status()["approved"])
        with self.assertRaisesRegex(MangaError, "expired"):
            require_approved(self.project)
        self.source.write_text("異稿", encoding="utf-8")
        self.assertTrue(self.status()["approved"])
        Image.new("RGB", (100, 100), "black").save(self.root / "assets/p001/a.png")
        self.assertFalse(self.status()["approved"])
        self.record("unlock")

    def test_repair_limit(self):
        finding = {"target": "p001/b/s1", "severity": "warning",
                   "evidence": "門番の声が弱い", "fix": "語尾を強調"}
        with self.assertRaisesRegex(MangaError, "target"):
            self.record("request_changes", [{**finding, "target": "p001/x"}])
        for remaining in (2, 1, 0):
            result = self.record("request_changes", [finding])
            self.assertEqual(result["remaining_rounds"], remaining)
            self.assertEqual(result["findings"], [finding])
            if remaining:
                with self.assertRaisesRegex(MangaError, "Unchanged"):
                    self.record("request_changes", [finding])
            with self.assertRaisesRegex(MangaError, "Unchanged"):
                self.record("approve")
            self.change_text()
        with self.assertRaisesRegex(MangaError, "limit"):
            self.record("request_changes", [finding])
