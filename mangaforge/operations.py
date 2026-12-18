"""Compact production queries and validated edits shared by the CLI and MCP."""
from collections import Counter
from copy import copy, deepcopy

from .core import MangaError, digest, schema_errors

STATES = ("ready", "missing", "stale", "modified", "untracked", "blocked")


def production_status(project, page_id=None, query="", state=None, character=None):
    """Return only matching panels, in project and reading order."""
    if state is not None and state not in STATES:
        raise MangaError(f"Choose an artwork state from {', '.join(STATES)}")
    needle = query.casefold()
    counts = Counter()
    pages = []
    for page in project.selected(page_id):
        panels = []
        for panel in sorted(page["panels"], key=lambda p: p["order"]):
            art = panel["art"]
            if character is not None and character not in art["characters"]:
                continue
            overlays = [o["id"] for o in panel["overlays"]]
            fields = [page["id"], panel["id"], art["scene"], art["shot"],
                      art.get("scene_id", ""), *art["characters"], *overlays,
                      *panel.get("direction", {}).values(),
                      *(o["speaker"] for o in panel["overlays"] if "speaker" in o),
                      *(o["text"] for o in panel["overlays"])]
            if needle and not any(needle in f.casefold() for f in fields):
                continue
            item = {"panel_id": panel["id"], "order": panel["order"],
                    "characters": art["characters"], "overlay_ids": overlays}
            try:
                status = project.job(page, panel)["status"]
            except (MangaError, OSError) as exc:
                status = "blocked"
                item["error"] = str(exc)
            if state is not None and state != status:
                continue
            counts[status] += 1
            panels.append({**item, "status": status})
        if panels:
            pages.append({"page_id": page["id"], "revision": digest(page), "panels": panels})
    return {"project_revision": digest(project.data), "count": sum(counts.values()),
            "counts": dict(counts), "pages": pages}


def _target(items, ident, label):
    matches = [item for item in items if item["id"] == ident]
    if len(matches) != 1:
        raise MangaError(f"Unknown or duplicate {label} {ident!r}. Check IDs with status.")
    return matches[0]


def _apply(page, edit):
    if (not isinstance(edit, dict) or set(edit) - {"panel_id", "overlay_id", "set"}
            or not isinstance(edit.get("set"), dict) or not edit["set"]):
        raise MangaError("Use {panel_id, optional overlay_id, set: {field: value}} per edit.")
    target = _target(page["panels"], edit.get("panel_id"), "panel")
    if "overlay_id" in edit:
        target = _target(target["overlays"], edit["overlay_id"], "overlay")
    changes = deepcopy(edit["set"])
    if changes.keys() & {"id", "overlays"}:
        raise MangaError("IDs and overlay lists are protected. Address overlays by overlay_id.")
    if "art" in changes:
        if "overlay_id" in edit or not isinstance(changes["art"], dict):
            raise MangaError("Set art fields as an object on a panel.")
        target["art"].update(changes.pop("art"))
    if "direction" in changes and "overlay_id" not in edit:
        if not isinstance(changes["direction"], dict):
            raise MangaError("Set panel direction fields as an object.")
        target.setdefault("direction", {}).update(changes.pop("direction"))
    target.update(changes)


def patch_page(project, page_id, edits, expected_revision, dry_run=False):
    """Validate the entire batch before a single page write."""
    before = project.selected(page_id)[0]
    if expected_revision != digest(before):
        raise MangaError("Page revision mismatch. Read the current page and rebase edits.")
    if not isinstance(edits, list) or not edits:
        raise MangaError("Supply a nonempty JSON array of edits.")
    after = deepcopy(before)
    for index, edit in enumerate(edits):
        try:
            _apply(after, edit)
        except MangaError as exc:
            raise MangaError(f"edits[{index}]: {exc}") from exc
    errors = schema_errors(after, "page.schema.json", page_id)
    if errors:
        raise MangaError("Correct fields using the page schema.", errors)
    candidate = copy(project)
    candidate.pages = {**project.pages, page_id: after}
    validation = candidate.validate(page_id)
    if not validation["ok"]:
        raise MangaError("Correct the reported page issues before applying edits.", validation["issues"])

    changed, art_changed = [], []
    for old, new in zip(before["panels"], after["panels"]):
        if digest(old) == digest(new):
            continue
        changed.append(new["id"])
        try:
            previous = project.job(before, old)["job_hash"]
        except (MangaError, OSError):
            previous = None  # A previously broken reference may have been repaired.
        if previous != candidate.job(after, new)["job_hash"]:
            art_changed.append(new["id"])
    if changed and not dry_run:
        project.put_page(after, expected_revision)
    return {"page_id": page_id, "dry_run": dry_run, "revision": digest(after),
            "changed_panels": changed, "art_changed": art_changed, "issues": validation["issues"]}
