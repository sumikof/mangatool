"""Replay the selected acting and lettering edits in a fresh copy of the ferry story."""
import argparse
from pathlib import Path
from shutil import copyfile

from examples.crossing import build as original
from mangaforge.core import Project, atomic_json
from mangaforge.generation import generation
from mangaforge.operations import patch_page
from mangaforge.render import render

ART = Path(__file__).parent / "ferry/study"
CHOICES = [("p004", "c10", "release"), ("p004", "c09", "river"), ("p001", "c02", "arrival")]


def hashes(project):
    return {j["panel_id"]: j["asset_sha256"] for j in project.jobs(all_jobs=True)["jobs"]}


def lettering(project, trial):
    changes = {
        "p001": [("c02", dict(tail=[.773,.27], tail_curve=-.16))],
        "p002": [("c03", dict(tail=[.547,.53], tail_curve=-.22)),
                 ("c04", dict(tail=[.35,.69], tail_curve=.16)),
                 ("c05", dict(rect=[.806,.055,.129,.48], wrap=False))],
        "p008": [("c20", dict(rect=[.467,.04,.112,.49], tail=[.447,.294], tail_curve=.15, wrap=False))],
    }
    if trial:
        changes["p002"][-1] = ("c05", dict(rect=[.776,.028,.166,.407]))
        changes["p008"] = [("c20", dict(rect=[.465,.05,.131,.52], tail=[.433,.369], tail_curve=.18))]
    for pid, edits in changes.items():
        ops = [dict(panel_id=cid,overlay_id="voice",set=fields) for cid, fields in edits]
        if pid == "p002" and not trial:
            ops.append(dict(panel_id="c05", set={"art":{"focus":[.5,.15]}}))
        result = patch_page(project, pid, ops, project.snapshot(pid)["revision"])
        if result["art_changed"]:
            raise RuntimeError("Lettering invalidated artwork")


def build(root, trial=False):
    original(root)
    project = Project(root)
    before = hashes(project)
    output = root / "output"
    (root / "incoming").mkdir(exist_ok=True)
    for pid, cid, name in CHOICES:
        if trial and name == "river":
            name = "water"
        job = next(j for j in project.jobs(pid, True)["jobs"] if j["panel_id"] == cid)
        rel = f"incoming/{name}.png"
        copyfile(ART / (name+".png"), root / rel)
        item = generation(project, dict(action="register", page_id=pid, panel_id=cid,
                                        source=rel, expected_hash=job["job_hash"]))
        candidate = item["candidate_id"]
        proof = generation(project, dict(action="compare", candidate_id=candidate))
        copyfile(root / proof["path"], output / (name+"-pair.png"))
        generation(project, dict(action="promote", candidate_id=candidate,
                                 replace_sha256=proof["current_sha256"]))
    after = hashes(project)
    if {k for k in before if before[k] != after[k]} != {cid for _,cid,_ in CHOICES}:
        raise RuntimeError("Unexpected artwork difference")
    render(project, pdf=True, _destination="acting")
    lettering(project, trial)
    if hashes(project) != after or project.jobs()["count"]:
        raise RuntimeError("Art changed during lettering")
    result = render(project, layers=True, pdf=True)
    atomic_json(output / "changes.json", dict(before=before, after=after, issues=result["issues"]))
    print(result["issues"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--trial", action="store_true")
    args = parser.parse_args()
    build(args.directory, args.trial)
