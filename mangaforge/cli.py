from __future__ import annotations
import argparse
import json
from pathlib import Path
from .core import Project, MangaError, init_project, json_read, SCHEMA_DIR
from .render import render
from .operations import STATES, patch_page, production_status
from .layout import make_layout

class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise MangaError(f"{self.prog}: {message}. See {self.prog} --help.")


def main(argv=None):
    parser=JsonParser(prog="manga",description="Deterministic manga assembly for AI agents. All command results are JSON.")
    parser.add_argument("--project",default=".",help="Project root containing project.json")
    sub=parser.add_subparsers(dest="command",required=True)
    p=sub.add_parser("init");p.add_argument("directory");p.add_argument("--title",default="Untitled manga")
    p=sub.add_parser("layout");p.add_argument("--rows",required=True);p.add_argument("--margin",type=float,default=.055);p.add_argument("--gutter",type=float,default=.025);p.add_argument("--row-weights")
    p=sub.add_parser("schema");p.add_argument("type",choices=["project","page"])
    p=sub.add_parser("show");p.add_argument("--page")
    p = sub.add_parser("status", help="Find panels by IDs, scene, shot, dialogue or artwork state")
    p.add_argument("--page")
    p.add_argument("--query", default="")
    p.add_argument("--character", help="Exact character ID in the depicted cast")
    p.add_argument("--state", choices=STATES)
    p = sub.add_parser("flow", help="Inspect panel sequence, dialogue and art density")
    p.add_argument("--page", help="Page ID (default: all pages)")
    p.add_argument("--panel", help="Focus on this panel and adjacent beats. Requires --page.")
    p.add_argument("--sheet", action="store_true", help="Save a right-to-left draft contact sheet in preview/")
    p = sub.add_parser("patch-page", help="Apply a JSON array of edits to one page")
    p.add_argument("page")
    p.add_argument("file", help="JSON array of {panel_id, optional overlay_id, set: {...}}")
    p.add_argument("--expect", required=True, help="Page revision from status or show")
    p.add_argument("--dry-run", action="store_true")
    p=sub.add_parser("put-page");p.add_argument("file");p.add_argument("--expect")
    p=sub.add_parser("put-project");p.add_argument("file");p.add_argument("--expect",required=True)
    p=sub.add_parser("jobs");p.add_argument("--page");p.add_argument("--all",action="store_true")
    p=sub.add_parser("attach");p.add_argument("page");p.add_argument("panel");p.add_argument("image");p.add_argument("--expect");p.add_argument("--replace-sha256")
    p=sub.add_parser("validate");p.add_argument("--page");p.add_argument("--require-assets",action="store_true")
    p=sub.add_parser("render");p.add_argument("--page");p.add_argument("--draft",action="store_true");p.add_argument("--layers",action="store_true");p.add_argument("--pdf",action="store_true")
    p = sub.add_parser("generation", help="Manage artwork candidates and budgeted generation",
                       description="Submit one request with action list, register, compare, generate or promote. See GENERATION.md.")
    p.add_argument("file", help="JSON object, e.g. {\"action\":\"list\"}")
    p = sub.add_parser("review", help="Inspect or record a visual review of a page")
    p.add_argument("page")
    p.add_argument("action", nargs="?", default="status",
                   choices=["status", "request_changes", "approve", "unlock"])
    p.add_argument("--expect", help="Use revision from review status for all changes")
    p.add_argument("--reviewer", help="Reviewer name, required for changes")
    p.add_argument("--source", help="Original manuscript path relative to project root")
    p.add_argument("--findings", help="JSON array of {target, severity, evidence, fix or proposed_fix}. See REVIEW.md for optional fields.")
    p = sub.add_parser("publish", help="Export reviewed pages for print")
    p.add_argument("--bleed-mm", type=float, default=3, help="Bleed in mm (default 3)")
    p.add_argument("--marks-mm", type=float, default=5, help="Crop mark area in mm (default 5)")
    sub.add_parser("mcp")
    try:
        a=parser.parse_args(argv)
        if a.command=="init": result=init_project(Path(a.directory),a.title)
        elif a.command=="layout": result=make_layout([int(x) for x in a.rows.split(",")],a.margin,a.gutter,[float(x) for x in a.row_weights.split(",")] if a.row_weights else None)
        elif a.command=="schema": result=json_read(SCHEMA_DIR/f"{a.type}.schema.json")
        elif a.command=="mcp":
            from .mcp_server import serve
            serve(Path(a.project));return 0
        else:
            p=Project(a.project)
            if a.command=="show": result=p.snapshot(a.page)
            elif a.command == "flow":
                from .flow import editorial_flow
                result = editorial_flow(p, a.page, a.panel, a.sheet)
            elif a.command == "status":
                result = production_status(p, a.page, a.query, a.state, a.character)
            elif a.command == "patch-page":
                result = patch_page(p, a.page, json_read(Path(a.file)), a.expect, a.dry_run)
            elif a.command=="put-page": result=p.put_page(json_read(Path(a.file)),a.expect)
            elif a.command=="put-project": result=p.put_project(json_read(Path(a.file)),a.expect)
            elif a.command=="jobs": result=p.jobs(a.page,a.all)
            elif a.command=="attach": result=p.attach(a.page,a.panel,a.image,a.expect,a.replace_sha256)
            elif a.command == "generation":
                from .generation import generation
                result = generation(p, json_read(Path(a.file)))
            elif a.command == "review":
                from .review import review
                findings = json_read(Path(a.findings)) if a.findings else None
                result = review(p, a.page, a.action, expected_revision=a.expect,
                                findings=findings, source=a.source, reviewer=a.reviewer)
            elif a.command == "publish":
                from .publication import publish
                result = publish(p, bleed_mm=a.bleed_mm, marks_mm=a.marks_mm)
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
