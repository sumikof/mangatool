import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mangaforge.core import MangaError, Project, atomic_json, init_project


class ContextTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        init_project(self.root, "関所")
        project = Project(self.root)
        self.data = project.data
        self.page = project.pages["p001"]
        self.data["characters"]["traveler"]["views"] = {
            "front": ["references/front.png"],
            "profile": ["references/profile.png"],
        }
        for name in ("front", "profile", "scroll"):
            Image.new("RGB", (64, 64), "white").save(self.root / f"references/{name}.png")

    def save(self):
        atomic_json(self.root / "project.json", self.data)
        atomic_json(self.root / "pages/p001.json", self.page)
        return Project(self.root)

    def test_view_selection_and_hash_compatibility(self):
        # Existing generation record from the original init_project template.
        legacy_hash = "96a43748de197cf9567275ce725ebabaab4f1450f3766b68cd473bfec9b67815"
        self.assertEqual(self.save().jobs()["jobs"][0]["job_hash"], legacy_hash)
        for index, view in [(0, "profile"), (2, "front")]:
            self.page["panels"][index]["art"]["views"] = {"traveler": view}
        project = self.save()
        jobs = project.jobs()["jobs"]
        self.assertEqual([r["path"] for r in jobs[0]["references"]], ["references/profile.png"])
        self.assertIn("profile", jobs[0]["prompt"])
        for job in jobs:
            project.attach("p001", job["panel_id"], self.root / "references/front.png", job["job_hash"])
        Image.new("RGB", (64, 64), "black").save(self.root / "references/profile.png")
        self.assertEqual([(j["panel_id"], j["status"]) for j in project.jobs()["jobs"]], [("a", "stale")])

    def test_unknown_or_offscreen_view(self):
        for request in [{"guard": "front"}, {"traveler": "back"}]:
            with self.subTest(request=request):
                self.page["panels"][0]["art"]["views"] = request
                with self.assertRaisesRegex(MangaError, "view|View"):
                    self.save().jobs()

    def test_view_paths_are_deduplicated_and_confined(self):
        art = self.page["panels"][0]["art"]
        art["views"] = {"traveler": "front"}
        art["references"] = ["references/front.png"]
        self.assertEqual(len(self.save().jobs()["jobs"][0]["references"]), 1)
        self.data["characters"]["traveler"]["views"]["front"] = ["../outside.png"]
        with self.assertRaisesRegex(MangaError, "outside project"):
            self.save().jobs()

    def test_only_visible_story_dependencies(self):
        self.data["continuity"] = story = {
            "version": 1, "work_id": "gate", "chapters": {"c": "序"},
            "episodes": {"e": {"chapter_id": "c", "title": "東海道"}},
            "locations": {"gate": "木戸"}, "outfits": {"robe": "麻衣"},
            "props": {"letter": {"description": "密書", "references": ["references/scroll.png"]}},
            "scenes": {"s": {
                "episode_id": "e", "time": "夜明け", "location_id": "gate",
                "states": {"guard": {"emotion": "動揺"},
                           "traveler": {"outfit_id": "robe", "props": ["letter"]}},
            }},
        }
        for panel in self.page["panels"]:
            panel["art"]["scene_id"] = "s"
        self.page["panels"][3]["art"]["props"] = ["letter"]
        jobs = self.save().jobs()["jobs"]
        self.assertIn("麻衣", jobs[0]["prompt"])
        self.assertNotIn("動揺", jobs[0]["prompt"])
        self.assertNotIn("密書", jobs[1]["prompt"])
        self.assertEqual(jobs[3]["references"][0]["path"], "references/scroll.png")
        story["episodes"]["e"]["title"] = "改題"
        story["scenes"]["s"]["states"]["guard"]["emotion"] = "怒り"
        updated = self.save().jobs()["jobs"]
        self.assertEqual([j["panel_id"] for j, k in zip(jobs, updated)
                          if j["job_hash"] != k["job_hash"]], ["b"])
