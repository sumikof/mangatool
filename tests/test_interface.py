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
from mangaforge.core import init_project


class ProductionInterfaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        init_project(self.root, "関所")
        (self.root / "source.md").write_text("夜明けの関所で、旅人は足を止めた。", encoding="utf-8")

    def cli(self, *args, code=0):
        with redirect_stdout(StringIO()) as out:
            status = main(["--project", str(self.root), *args])
        self.assertEqual(status, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_cli_errors_are_json(self):
        for args in [("review", "p001", "invalid"), ("publish", "--marks-mm", "bad"),
                     ("generation",), ("publish",), ("review", "p001", "approve")]:
            with self.subTest(args=args):
                result = self.cli(*args, code=2)
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"]["message"])

    def test_candidate_workflow(self):
        path = self.root / "request.json"

        def request(action, **fields):
            path.write_text(json.dumps({"action": action, **fields}), encoding="utf-8")
            return self.cli("generation", str(path))

        job = self.cli("jobs")["jobs"][0]
        Image.new("RGB", (450, 220), "gray").save(self.root / "candidate.png")
        candidate = request("register", page_id=job["page_id"], panel_id=job["panel_id"],
                            expected_hash=job["job_hash"], source="candidate.png")
        self.assertEqual(self.cli("status")["counts"], {"missing": 4})
        self.assertIn(candidate["candidate_id"], json.dumps(request("list")))
        request("promote", candidate_id=candidate["candidate_id"])
        self.assertEqual(self.cli("status")["counts"]["ready"], 1)

    def test_protocol(self):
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

                    async def invoke(name, **args):
                        result = await client.call_tool(name, args)
                        self.assertFalse(result.isError, result.content)
                        return json.loads(result.content[0].text)

                    self.assertEqual(await invoke("review_page", page_id="p001"),
                                     self.cli("review", "p001"))
                    self.assertFalse((await invoke("publish"))["ok"])
                    error = await invoke("generation", request={"action": "invalid"})
                    self.assertTrue(error["error"]["message"])

        asyncio.run(run())
