import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from mangaforge.core import MangaError, Project, init_project


class ContinuityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        init_project(self.root, "関所")
        self.project = Project(self.root)
        self.story = {
            "version": 1, "work_id": "sekisho",
            "chapters": {"c1": "関所"},
            "episodes": {"e1": {"chapter_id": "c1", "title": "旅人"}},
            "locations": {"gate": "閉じた木戸"},
            "outfits": {"robe": "破れた麻衣"},
            "props": {"bag": "小さな袋"},
            "scenes": {"s1": {
                "episode_id": "e1", "location_id": "gate", "time": "朝",
                "states": {"traveler": {"outfit_id": "robe", "props": ["bag"],
                                        "emotion": "緊張", "position": "右", "injuries": "左肩に傷"}},
            }},
        }

    def update(self):
        snapshot = self.project.snapshot()
        data = deepcopy(snapshot["project"])
        data["continuity"] = deepcopy(self.story)
        self.project.put_project(data, snapshot["revision"])

    def test_selective_changes(self):
        self.update()
        snapshot = self.project.snapshot("p001")
        page = deepcopy(snapshot["page"])
        for panel in page["panels"]:
            panel["art"]["scene_id"] = "s1"
        self.project.put_page(page, snapshot["revision"])
        jobs = self.project.jobs()["jobs"]
        self.assertIn("左肩に傷", jobs[0]["prompt"])
        self.assertNotIn("左肩に傷", jobs[1]["prompt"])
        self.story["chapters"]["c1"] = "改題"
        self.story["props"]["bag"] = "赤い巾着"
        self.update()
        new_jobs = Project(self.root).jobs()["jobs"]
        self.assertEqual([j["panel_id"] for j, k in zip(jobs, new_jobs)
                          if j["job_hash"] != k["job_hash"]], ["a", "c"])

    def test_reject_invalid_version_and_unbound_links(self):
        self.story["version"] = 2
        with self.assertRaises(MangaError) as caught:
            self.update()
        self.assertEqual(caught.exception.issues[0]["code"], "SCHEMA")
        self.story["version"] = 1
        self.story["props"].clear()
        self.story["episodes"]["e1"]["chapter_id"] = "absent"
        with self.assertRaises(MangaError) as caught:
            self.update()
        self.assertEqual(sum(i["code"] == "CONTINUITY_REFERENCE" for i in caught.exception.issues), 2)
        self.assertNotIn("continuity", Project(self.root).data)

    def test_reject_unknown_scene(self):
        snapshot = self.project.snapshot("p001")
        page = deepcopy(snapshot["page"])
        page["panels"][0]["art"]["scene_id"] = "absent"
        with self.assertRaises(MangaError) as caught:
            self.project.put_page(page, snapshot["revision"])
        self.assertTrue(any("absent" in i["message"] for i in caught.exception.issues))

    def test_concurrent_writers(self):
        other = Project(self.root)
        snapshot = other.snapshot("p001")
        page = snapshot["page"]
        page["note"] = "採用"
        self.project.put_page(page, snapshot["revision"])
        page["note"] = "別案"
        with self.assertRaisesRegex(MangaError, "revision mismatch"):
            other.put_page(page, snapshot["revision"])
        self.assertEqual(Project(self.root).pages["p001"]["note"], "採用")
        snapshot = other.snapshot()
        self.update()
        with self.assertRaisesRegex(MangaError, "revision mismatch"):
            other.put_project(snapshot["project"], snapshot["revision"])
        lock = self.root / ".mangaforge.lock"
        lock.mkdir()
        with self.assertRaisesRegex(MangaError, "busy"):
            self.update()
        self.assertTrue(lock.is_dir())

    def test_invalid_raster_geometry(self):
        panels = self.project.pages["p001"]["panels"]
        panels[0]["overlays"][0]["rect"] = [.1, .1, .0000001, .0000001]
        panels[1]["polygon"] = [[0, 0]] * 3
        panels[2]["polygon"] = [[0, 0], [1, 1], [1, 0], [0, .5]]
        panels[3]["polygon"] = [[0, 0], [1, 0], [.5, .5], [1, 1], [0, 1], [0, 0]]
        errors = [(i["location"], i["code"]) for i in self.project.validate()["issues"]
                  if i["severity"] == "error"]
        self.assertEqual(errors, [("p001/a/n1", "OVERLAY_SIZE"), ("p001/b", "PANEL_POLYGON"),
                                  ("p001/c", "PANEL_POLYGON")])
