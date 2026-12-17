from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from .core import Project, MangaError, init_project, json_read, SCHEMA_DIR
from .render import render
from .layout import make_layout

def main(argv=None):
    parser=argparse.ArgumentParser(prog="manga",description="Deterministic manga assembly for AI agents. All command results are JSON.")
    parser.add_argument("--project",default=".",help="Project root containing project.json")
    sub=parser.add_subparsers(dest="command",required=True)
    p=sub.add_parser("init");p.add_argument("directory");p.add_argument("--title",default="Untitled manga")
    p=sub.add_parser("layout");p.add_argument("--rows",required=True);p.add_argument("--margin",type=float,default=.055);p.add_argument("--gutter",type=float,default=.025);p.add_argument("--row-weights")
    p=sub.add_parser("schema");p.add_argument("type",choices=["project","page"])
    p=sub.add_parser("show");p.add_argument("--page")
    p=sub.add_parser("put-page");p.add_argument("file");p.add_argument("--expect")
    p=sub.add_parser("put-project");p.add_argument("file");p.add_argument("--expect",required=True)
    p=sub.add_parser("jobs");p.add_argument("--page");p.add_argument("--all",action="store_true")
    p=sub.add_parser("attach");p.add_argument("page");p.add_argument("panel");p.add_argument("image");p.add_argument("--expect")
    p=sub.add_parser("validate");p.add_argument("--page");p.add_argument("--require-assets",action="store_true")
    p=sub.add_parser("render");p.add_argument("--page");p.add_argument("--draft",action="store_true");p.add_argument("--layers",action="store_true");p.add_argument("--pdf",action="store_true")
    sub.add_parser("mcp")
    a=parser.parse_args(argv)
    try:
        if a.command=="init": result=init_project(Path(a.directory),a.title)
        elif a.command=="layout": result=make_layout([int(x) for x in a.rows.split(",")],a.margin,a.gutter,[float(x) for x in a.row_weights.split(",")] if a.row_weights else None)
        elif a.command=="schema": result=json_read(SCHEMA_DIR/f"{a.type}.schema.json")
        elif a.command=="mcp":
            from .mcp_server import serve
            serve(Path(a.project));return 0
        else:
            p=Project(a.project)
            if a.command=="show": result=p.snapshot(a.page)
            elif a.command=="put-page": result=p.put_page(json_read(Path(a.file)),a.expect)
            elif a.command=="put-project": result=p.put_project(json_read(Path(a.file)),a.expect)
            elif a.command=="jobs": result=p.jobs(a.page,a.all)
            elif a.command=="attach": result=p.attach(a.page,a.panel,a.image,a.expect)
            elif a.command=="validate": result=p.validate(a.page,a.require_assets)
            else: result=render(p,a.page,a.draft,a.layers,a.pdf)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result.get("ok",True) else 2
    except (MangaError,OSError,ImportError,ValueError) as exc:
        error={"code":type(exc).__name__,"message":str(exc)}
        if getattr(exc,"issues",None) is not None: error["issues"]=exc.issues
        print(json.dumps({"ok":False,"error":error},ensure_ascii=False))
        return 2

if __name__=="__main__":
    raise SystemExit(main())
