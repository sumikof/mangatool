import asyncio
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image
from mangaforge.core import Project, init_project, MangaError, atomic_json
from mangaforge.render import render
from mangaforge.layout import make_layout

class ToolTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        init_project(self.root,"Test")
    def tearDown(self): self.temp.cleanup()
    def p(self): return Project(self.root)
    def artwork(self):
        target=self.root/"input.png"
        Image.new("RGB",(1000,800),"#9c9c9c").save(target)
        return target
    def attach_all(self):
        target=self.artwork()
        p=self.p()
        for j in p.jobs()["jobs"]:
            p.attach(j["page_id"],j["panel_id"],target,j["job_hash"])
    def test_draft_and_strict_render(self):
        self.assertTrue(self.p().validate()["ok"])
        with self.assertRaises(MangaError): render(self.p())
        preview=render(self.p(),draft=True,layers=True,pdf=True)
        self.assertEqual(preview["pages"][0]["panels"][0]["artwork_status"],"missing")
        self.assertTrue((self.root/"output/p001.overlays.png").is_file())
        self.assertTrue((self.root/"output/book.pdf").read_bytes().startswith(b"%PDF"))
        self.attach_all()
        self.assertTrue(self.p().validate(require_assets=True)["ok"])
        r1=render(self.p());r2=render(self.p())
        self.assertEqual(r1["pages"][0]["sha256"],r2["pages"][0]["sha256"])
        with Image.open(self.root/"output/p001.png") as im:
            self.assertEqual(im.size,(1600,2260))
    def test_fingerprints(self):
        self.attach_all()
        p=self.p();snapshot=p.snapshot("p001")
        old_hash=p.jobs("p001",True)["jobs"][0]["job_hash"]
        page=copy.deepcopy(snapshot["page"])
        page["panels"][0]["overlays"][0]["text"]="今日は晴れ。"
        p.put_page(page,snapshot["revision"])
        p=self.p()
        self.assertEqual(p.jobs("p001",True)["jobs"][0]["job_hash"],old_hash)
        self.assertEqual(p.jobs()["count"],0)
        snapshot=p.snapshot("p001")
        page=copy.deepcopy(snapshot["page"])
        page["panels"][0]["art"]["scene"]="An entirely different scene"
        p.put_page(page,snapshot["revision"])
        jobs=self.p().jobs()["jobs"]
        self.assertEqual([(x["panel_id"],x["status"]) for x in jobs],[("a","stale")])
        with self.assertRaises(MangaError): self.p().attach("p001","a",self.artwork(),old_hash)
    def test_revisions_and_new_page(self):
        p=self.p();snapshot=p.snapshot("p001");page=copy.deepcopy(snapshot["page"])
        with self.assertRaises(MangaError): p.put_page(page,"invalid")
        page["id"]="p002"
        p.put_page(page)
        self.assertEqual(list(self.p().pages),["p001","p002"])
        p=self.p();snap=p.snapshot();data=copy.deepcopy(snap["project"])
        data["style"]["positive"]+=" High contrast."
        p.put_project(data,snap["revision"])
        self.assertTrue(self.p().data["style"]["positive"].endswith("High contrast."))
    def test_validation(self):
        p=self.p();page=copy.deepcopy(p.snapshot("p001")["page"])
        page["panels"][2]["rect"]=page["panels"][1]["rect"]
        page["panels"][0]["overlays"][0]["text"]="長"*400
        atomic_json(self.root/"pages/p001.json",page)
        result=self.p().validate()
        codes={i["code"] for i in result["issues"]}
        self.assertFalse(result["ok"])
        self.assertIn("PANEL_OVERLAP",codes)
        self.assertIn("TEXT_OVERFLOW",codes)
    def test_layout(self):
        result=make_layout([1,2,1],row_weights=[1,.75,1.25])
        panels=result['panels']
        self.assertEqual([p['order'] for p in panels],[1,2,3,4])
        self.assertGreater(panels[1]['rect'][0],panels[2]['rect'][0])
        self.assertGreater(panels[3]['rect'][1],panels[2]['rect'][1])
    def test_references(self):
        reference=self.root/"references/style.png"
        Image.new("RGB",(64,64),"white").save(reference)
        data=self.p().data
        data["style"]["references"]=["references/style.png"]
        atomic_json(self.root/"project.json",data)
        self.attach_all()
        Image.new("RGB",(64,64),"black").save(reference)
        self.assertTrue(all(j["status"]=="stale" for j in self.p().jobs()["jobs"]))
    def test_mcp_protocol(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("MCP dependency unavailable")
        async def run():
            params=StdioServerParameters(command=sys.executable,args=["-m","mangaforge","--project",str(self.root),"mcp"])
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    names={t.name for t in (await session.list_tools()).tools}
                    self.assertIn("list_art_jobs",names)
                    self.assertIn("put_page",names)
                    self.assertIn("preview_page",names)
                    result=await session.call_tool("list_art_jobs",{})
                    self.assertFalse(result.isError)
                    self.assertIn("job_hash",result.content[0].text)
                    preview=await session.call_tool("preview_page",{"page_id":"p001"})
                    self.assertFalse(preview.isError)
                    self.assertEqual(preview.content[0].type,"image")
        asyncio.run(run())

if __name__=="__main__": unittest.main()
