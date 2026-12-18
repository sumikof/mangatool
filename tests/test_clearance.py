from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mangaforge.core import Project, init_project, MangaError
from mangaforge.operations import patch_page
from mangaforge.render import _shape_mask


class ClearanceTest(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        init_project(self.root, "渡し")
        self.project = Project(self.root)
        self.rev = self.project.snapshot("p001")["revision"]

    def change(self, rect, contour="soft"):
        return patch_page(self.project, "p001", [
            {"panel_id":"b","set":{"keep_clear":[{"label":"face","rect":rect}]}},
            {"panel_id":"b","overlay_id":"s1","set":{"rect":[.1,.1,.4,.65],
              "kind":"speech","text":"一文。","tail":[.9,.425],"contour":contour}}
        ], self.rev)

    def test_body_and_tail_block_writes(self):
        for rect in ([.25,.3,.08,.08], [.68,.41,.1,.04], [.95,.3,.2,.1]):
            with self.assertRaises(MangaError) as cm:
                self.change(rect)
            self.assertTrue(any(i["code"] in {"ART_OCCLUDED","KEEP_CLEAR_BOUNDS"}
                                for i in cm.exception.issues))
            self.assertEqual(Project(self.root).snapshot("p001")["revision"], self.rev)

    def test_clear_corner_preserves_art(self):
        self.assertEqual(self.change([.101,.101,.02,.025])["art_changed"], [])

    def test_contour_repeatability(self):
        o = dict(kind="speech",rect=[.1,.1,.8,.8])
        original = _shape_mask(o,200,300).tobytes()
        o["contour"] = "soft"
        changed = _shape_mask(o,200,300).tobytes()
        self.assertNotEqual(original,changed)
        self.assertEqual(changed,_shape_mask(o,200,300).tobytes())
