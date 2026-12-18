"""Record editorial decisions independently of mechanical validation."""
from .core import MangaError, atomic_json, digest, file_digest, json_read, safe_path, serialized_write
from .render import find_font

MAX_ROUNDS = 3


def _history(project, page_id):
    project.selected(page_id)
    path = safe_path(project.root, f"reviews/{page_id}.json")
    if not path.exists():
        return path, []
    data = json_read(path)
    if (not isinstance(data, dict) or data.get("version") != 1 or
            not isinstance(data.get("events"), list) or not data["events"] or
            any(not isinstance(e, dict) or e.get("action") not in ("approve", "unlock", "request_changes")
                or not isinstance(e.get("findings"), list)
                or any(not isinstance(f, dict) for f in e["findings"])
                or not {"source", "state", "reviewer", "findings"} <= e.keys() for e in data["events"])):
        raise MangaError(f"Invalid review history for {page_id}. Restore it before editing.")
    return path, data["events"]


def ensure_unlocked(project, page_id=None):
    for page in project.selected(page_id):
        _, events = _history(project, page["id"])
        if events and events[-1]["action"] == "approve":
            raise MangaError(f"Approved page {page['id']} is locked. Explicitly unlock it before editing.")


def _state(project, page, source):
    path = safe_path(project.root, source)
    original = file_digest(path) if path.is_file() and path.stat().st_size else None
    state = {"project": digest(project.data), "page": digest(page), "source": source,
             "source_sha256": original, "art": {}}
    try:
        state["font"] = file_digest(find_font(project))
        for job in project.jobs(page["id"], True)["jobs"]:
            state["art"][job["panel_id"]] = [job["job_hash"], job["status"], job.get("asset_sha256")]
    except MangaError as exc:
        # Even if dependencies disappear, the reviewer must be able to unlock.
        state["blocked"] = str(exc)
    return state


_REQUIRED = {"target", "severity", "evidence"}
_REMEDIES = {"fix", "proposed_fix"}
_FIELDS = _REQUIRED | _REMEDIES | {
    "category", "reader_impact", "root_cause", "cause_basis", "regeneration_required", "status",
}


def _check_findings(page, findings, scenes):
    pid = page["id"]
    targets = {pid}
    for panel in page["panels"]:
        key = f"{pid}/{panel['id']}"
        scoped = {key, *(f"{key}/{o['id']}" for o in panel["overlays"])}
        targets.update(scoped)
        scene = scenes.get(panel["art"].get("scene_id"))
        if scene:
            targets.update(f"{scene['episode_id']}/{target}" for target in scoped)
    if not isinstance(findings, list) or not findings:
        raise MangaError("Provide a nonempty list of findings.")
    for index, item in enumerate(findings):
        label = f"findings[{index}]"
        if not isinstance(item, dict) or not _REQUIRED <= item.keys():
            raise MangaError(f"{label}: supply target, severity, evidence and a proposed_fix.")
        if item.keys() - _FIELDS:
            raise MangaError(f"{label}: unknown field. See REVIEW.md.")
        if len(_REMEDIES & item.keys()) != 1:
            raise MangaError(f"{label}: provide exactly one of proposed_fix or fix.")
        for field, value in item.items():
            if field == "regeneration_required":
                if type(value) is not bool:
                    raise MangaError(f"{label}.{field} must be true or false.")
            elif not isinstance(value, str) or not value.strip():
                raise MangaError(f"{label}.{field} must be nonempty text.")
        if item["target"] not in targets:
            raise MangaError(f"{label}: check target against page[/panel[/overlay]] IDs.")
        if item["severity"] not in ("error", "warning", "critical", "major", "minor"):
            raise MangaError(f"{label}: choose critical, major, minor, error or warning for severity.")
        if "cause_basis" in item and ("root_cause" not in item or
                                      item["cause_basis"] not in ("hypothesis", "verified")):
            raise MangaError(f"{label}: cause_basis requires root_cause and hypothesis or verified.")
        if item.get("status", "open") not in ("open", "resolved"):
            raise MangaError(f"{label}: choose open or resolved for status.")
    if all(item.get("status") == "resolved" for item in findings):
        raise MangaError("Request changes only for open issues. If all are resolved, review for approval.")


@serialized_write
def review(project, page_id, action="status", expected_revision=None, findings=None,
           source=None, reviewer=None):
    """A revision covers both content dependencies and previous decisions."""
    path, events = _history(project, page_id)
    page = project.pages[page_id]
    last = events[-1] if events else {}
    source = source if source is not None else last.get("source", "source.md")
    if not isinstance(source, str) or not source.strip():
        raise MangaError("Supply a project-relative source path.")
    state = _state(project, page, source)
    rounds = 0
    for event in reversed(events):
        if event["action"] != "request_changes":
            break
        rounds += 1

    def status():
        current = events[-1] if events else {}
        locked = current.get("action") == "approve"
        return {"page_id": page_id, "revision": digest([events, state]), "source": source,
                "source_sha256": state["source_sha256"], "locked": locked,
                "approved": locked and current["state"] == state,
                "remaining_rounds": MAX_ROUNDS - rounds, "last_action": current.get("action"),
                "open_count": sum(f.get("status", "open") == "open" for f in current.get("findings", [])),
                "findings": current.get("findings", []), "blocked": state.get("blocked")}

    if action == "status":
        return status()
    if expected_revision != status()["revision"]:
        raise MangaError("Review revision mismatch. Refresh status and inspect the latest page.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise MangaError("Supply the reviewer name or agent ID.")
    if action == "unlock":
        if not status()["locked"]:
            raise MangaError("Only approved pages can be unlocked.")
    elif action in ("approve", "request_changes"):
        ensure_unlocked(project, page_id)
        if not state["source_sha256"]:
            raise MangaError("Provide a nonempty original source file inside the project.")
        if last.get("state") == state and last["action"] == "request_changes":
            raise MangaError("Unchanged page. Apply corrections before another review.")
        if action == "approve":
            result = project.validate(page_id, require_assets=True)
            if not result["ok"] or "blocked" in state:
                raise MangaError("Resolve validation errors before approval.", result["issues"])
            rounds = 0
        else:
            _check_findings(page, findings, project.data.get("continuity", {}).get("scenes", {}))
            if rounds >= MAX_ROUNDS:
                raise MangaError("Repair limit reached. Stop automatic retries and escalate for editorial review.")
            rounds += 1
    else:
        raise MangaError("Choose status, approve, request_changes or unlock.")
    if action != "request_changes" and findings:
        raise MangaError("Findings require request_changes.")
    events.append({"action": action, "reviewer": reviewer, "source": source,
                   "state": state, "findings": findings or []})
    atomic_json(path, {"version": 1, "events": events})
    return status()


def require_approved(project):
    """Call within the publisher's write lock before producing any output."""
    result = project.validate(require_assets=True)
    if not result["ok"]:
        raise MangaError("Resolve validation errors before publication.", result["issues"])
    for pid, page in project.pages.items():
        _, events = _history(project, pid)
        if not events or events[-1]["action"] != "approve":
            raise MangaError(f"Review and approve {pid} before publication.")
        event = events[-1]
        if event["state"] != _state(project, page, event["source"]):
            raise MangaError(f"Approval expired for {pid}. Unlock, inspect and approve again.")
