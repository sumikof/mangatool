import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from mangaforge.cli import main
from mangaforge.core import MangaError, Project, init_project
from mangaforge.operations import patch_page, production_status


class OperationsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        init_project(self.root, "旅")
        self.project = Project(self.root)
        self.rev = self.project.snapshot("p001")["revision"]
        self.page = self.root / "pages/p001.json"
        self.edits = [
            {"panel_id": "b", "overlay_id": "s1", "set": {"text": "待て。"}},
            {"panel_id": "a", "set": {"art": {"shot": "Extreme wide"}}},
        ]

    def test_status(self):
        self.assertEqual(production_status(self.project, query="TRAVELER")["count"], 3)
        found = production_status(self.project, character="traveler", state="missing")
        self.assertEqual(found["counts"], {"missing": 2})
        self.assertEqual([x["panel_id"] for x in found["pages"][0]["panels"]], ["a", "c"])
        self.assertEqual(production_status(self.project, query="何者")["count"], 1)
        self.assertEqual(production_status(self.project, state="ready")["pages"], [])
        self.project.data["characters"]["guard"]["references"] = ["missing.png"]
        blocked = production_status(self.project, state="blocked")
        self.assertEqual(blocked["pages"][0]["panels"][0]["panel_id"], "b")

    def test_preview_and_apply(self):
        before = self.page.read_bytes()
        plan = patch_page(self.project, "p001", self.edits, self.rev, dry_run=True)
        self.assertEqual(self.page.read_bytes(), before)
        self.assertEqual(self.project.snapshot("p001")["revision"], self.rev)
        self.assertEqual(plan["art_changed"], ["a"])
        self.assertEqual(plan["changed_panels"], ["a", "b"])
        result = patch_page(self.project, "p001", self.edits, self.rev)
        self.assertEqual(result["revision"], plan["revision"])
        saved = Project(self.root).snapshot("p001")
        self.assertEqual(saved["revision"], plan["revision"])
        self.assertEqual(saved["page"]["panels"][1]["overlays"][0]["text"], "待て。")
        with self.assertRaisesRegex(MangaError, "revision"):
            patch_page(self.project, "p001", self.edits, self.rev)
        retry = patch_page(self.project, "p001", self.edits, saved["revision"])
        self.assertEqual(retry["changed_panels"], [])

    def test_invalid_batch_never_writes(self):
        before = self.page.read_bytes()
        for invalid in (None, {"overlay_id": "unknown"}, {"set": {"id": "renamed"}},
                        {"set": {"overlays": []}}, {"set": {"order": 1}},
                        {"set": {"art": {"shot": ""}}}, {"set": {"unexpected": True}}):
            edit = {"panel_id": "b", "set": {"border": False}, **invalid} if invalid else invalid
            with self.subTest(edit=edit), self.assertRaises(MangaError):
                patch_page(self.project, "p001", self.edits + [edit], self.rev)
            self.assertEqual(self.page.read_bytes(), before)
            self.assertEqual(self.project.snapshot("p001")["revision"], self.rev)

    def test_cli(self):
        path = self.root / "batch.json"
        path.write_text(json.dumps(self.edits), encoding="utf-8")
        for args, key in [
            (["status", "--query", "何者"], "pages"),
            (["patch-page", "p001", str(path), "--expect", self.rev, "--dry-run"], "art_changed")
        ]:
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(["--project", str(self.root), *args]), 0)
            self.assertTrue(json.loads(out.getvalue())[key])

    def test_mcp_status_and_preview(self):
        import asyncio
        import sys
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("MCP dependency unavailable")

        async def run():
            params = StdioServerParameters(
                command=sys.executable, args=["-m", "mangaforge", "--project", str(self.root), "mcp"]
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()
                    result = await client.call_tool("production_status", {"character": "guard"})
                    self.assertFalse(result.isError)
                    page = json.loads(result.content[0].text)["pages"][0]
                    self.assertEqual(page["panels"][0]["panel_id"], "b")
                    preview = await client.call_tool("patch_page", {
                        "page_id": page["page_id"], "expected_revision": page["revision"],
                        "edits": self.edits, "dry_run": True
                    })
                    self.assertFalse(preview.isError)
                    self.assertEqual(json.loads(preview.content[0].text)["art_changed"], ["a"])

        asyncio.run(run())
        self.assertEqual(Project(self.root).snapshot("p001")["revision"], self.rev)
