import json
import tempfile
import unittest
from pathlib import Path

from mangaforge.core import MangaError, Project, init_project
from mangaforge.review import review


class FindingsTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        init_project(self.root, "関所")
        self.project = Project(self.root)
        (self.root / "source.md").write_text("門番は旅人を呼び止めた。", encoding="utf-8")
        self.item = {
            "target": "p001/b/s1", "category": "dialogue", "severity": "major",
            "evidence": "尾が門番の口を越えている", "reader_impact": "旅人の発話に見える",
            "root_cause": "下絵と本描きで口元の位置が変わった", "cause_basis": "hypothesis",
            "proposed_fix": "尾を門番側に短くする", "regeneration_required": False,
            "status": "open",
        }

    def request(self, findings):
        revision = review(self.project, "p001")["revision"]
        return review(self.project, "p001", "request_changes", revision, findings, reviewer="編集")

    def test_round_trip_and_legacy(self):
        old = {"target": "p001", "severity": "warning", "evidence": "字が小さい", "fix": "拡大"}
        findings = [old, self.item, dict(self.item, target="p001/a", status="resolved")]
        self.assertEqual(self.request(findings)["open_count"], 2)
        self.assertEqual(review(Project(self.root), "p001")["findings"], findings)
        snap = self.project.snapshot("p001")
        snap["page"]["panels"][1]["overlays"][0]["tail"] = [.48, .62]
        self.project.put_page(snap["page"], snap["revision"])
        self.assertEqual(self.request([old, dict(self.item, status="resolved")])["open_count"], 1)
        history = json.loads((self.root / "reviews/p001.json").read_text(encoding="utf-8"))
        self.assertEqual(history["events"][0]["findings"], findings)

    def test_rejection_is_atomic(self):
        for kwargs in ({"regeneration_required": 0}, {"status": "resolved"}, {"status": "unknown"},
                       {"reader_impact": " "}, {"category": []}, {"fix": "x"}, {"regnerate": False},
                       {"target": "missing/p001/b"}, {"cause_basis": "maybe"}, {"severity": "high"}):
            with self.subTest(**kwargs), self.assertRaises(MangaError):
                self.request([dict(self.item, **kwargs)])
        self.assertFalse((self.root / "reviews/p001.json").exists())
        self.assertEqual(review(self.project, "p001")["remaining_rounds"], 3)

    def test_episode_is_scoped_to_actual_scene(self):
        snap = self.project.snapshot()
        snap["project"]["continuity"] = {
            "version": 1, "work_id": "gate", "chapters": {"c": "門"},
            "episodes": {"ep": {"chapter_id": "c", "title": "関所"}},
            "locations": {"gate": "関所前"},
            "scenes": {"entrance": {"episode_id": "ep", "location_id": "gate", "time": "朝"}},
        }
        self.project.put_project(snap["project"], snap["revision"])
        page = self.project.snapshot("p001")
        page["page"]["panels"][1]["art"]["scene_id"] = "entrance"
        self.project.put_page(page["page"], page["revision"])
        for target in ("ep/p001/a", "other/p001/b/s1"):
            with self.assertRaisesRegex(MangaError, "target"):
                self.request([dict(self.item, target=target)])
        valid = dict(self.item, target="ep/p001/b/s1")
        self.assertEqual(self.request([valid])["findings"], [valid])
