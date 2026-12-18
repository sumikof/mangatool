import asyncio
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

from mangaforge.cli import main
from mangaforge.core import MangaError, Project, init_project
from mangaforge.flow import editorial_flow


class FlowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        init_project(self.root, "関所")
        self.project = Project(self.root)

    def second_page(self):
        page = self.project.snapshot("p001")["page"]
        page["id"] = "p002"
        page["panels"].reverse()
        self.project.put_page(page)

    def test_context_and_counts(self):
        self.second_page()
        pages = editorial_flow(self.project)["pages"]
        for page in pages:
            self.assertEqual([p["panel_id"] for p in page["panels"]], list("abcd"))
            self.assertEqual(page["silent"], 1)
            self.assertEqual(page["dialogue_chars"], len("止まれ。何者だ？旅の者です。"))
            self.assertIsNone(page["panels"][0]["density"])
        focus = editorial_flow(self.project, "p002", "a")
        panels = [p for page in focus["pages"] for p in page["panels"]]
        self.assertEqual([p["panel_id"] for p in panels], ["d", "a", "b"])
        self.assertEqual([p["focus"] for p in panels], [False, True, False])
        self.assertEqual(panels[2]["lines"][0]["text"], "止まれ。\n何者だ？")
        self.assertEqual(editorial_flow(self.project, "p001", "a")["panel_count"], 2)
        for args in [(None, "a"), ("p002", "none"), ("missing", None)]:
            with self.assertRaises(MangaError):
                editorial_flow(self.project, *args)

    def test_art_and_draft_sheet(self):
        self.second_page()
        image = self.root / "ink.png"
        Image.new("RGB", (128, 64), "black").save(image)
        self.project.attach("p001", "a", image)
        before = self.project.snapshot()
        saved = self.root / "output/p001.png"
        saved.write_bytes(b"proof")
        report = editorial_flow(self.project, sheet=True)
        self.assertEqual(report["pages"][0]["panels"][0]["density"], {"ink": 1, "edges": 0})
        with Image.open(self.root / report["sheet"]) as sheet:
            self.assertEqual(sheet.getpixel((504, 110)), (0, 0, 0))
            self.assertNotEqual(sheet.getpixel((168, 110)), (0, 0, 0))
        self.assertEqual(saved.read_bytes(), b"proof")
        self.assertEqual(self.project.snapshot(), before)

    def test_cli(self):
        with redirect_stdout(StringIO()) as out:
            result = main(["--project", str(self.root), "flow", "--page", "p001", "--panel", "b"])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(out.getvalue()), editorial_flow(self.project, "p001", "b"))
        self.assertFalse((self.root / "preview").exists())

    def test_mcp(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("MCP dependency unavailable")

        async def run():
            params = StdioServerParameters(command=sys.executable,
                args=["-m", "mangaforge", "--project", str(self.root), "mcp"])
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()
                    result = await client.call_tool("editorial_flow", {"page_id":"p001", "panel_id":"b"})
                    self.assertFalse(result.isError, result.content)
                    self.assertEqual(json.loads(result.content[0].text), editorial_flow(self.project, "p001", "b"))
        asyncio.run(run())
