"""Rebuild the petition handoff study from the acting storyboard in a new directory."""
import argparse
from pathlib import Path
import shutil

from examples.acting import BASE, ART, storyboard
from examples.history import prepare
from mangaforge.core import Project, atomic_json
from mangaforge.generation import generation
from mangaforge.render import render


def build(root, first_pass=False):
    first, second = storyboard()
    approach, guard, paper, reply = first["panels"]
    approach["art"]["composition"] += " 閂はなく、左右の戸には独立した鉄輪。"
    paper["art"].update(scene="弥吉が袖から抜いた願い書を門番に突き出す。",
                        composition="右下の手から左上へ開いた和紙。門番の黒衣に白い紙と幾つもの爪印。")
    paper["art"]["characters"].append("guard")
    paper["direction"].update(acting="弥吉の指が用紙の右端を押さえる。")
    second["panels"][0]["direction"]["purpose"] = "村人の爪印を受け止める間"
    art = dict(ART, approach="petition/bank.png", petition="petition/paper.png")
    if not first_pass:
        art["challenge"] = "petition/guard.png"
        guard["art"].update(scene="門番が弥吉を低い声で制する。")
        guard["direction"]["acting"] = "感情を抑え、目を細めて短く言い放つ。"
    prepare(root, None, pages=[first, second])
    project = Project(root)
    # This insert shows the petition outside the sleeve. Scope its new state to
    # the detail shot so that other panels keep their previous visual inputs.
    snapshot = project.snapshot()
    story = snapshot["project"]["continuity"]
    story["props"]["shown"] = "弥吉が門番に示した、村人の爪印の並ぶ願い書"
    story["scenes"]["offer"] = dict(episode_id="ep1", location_id="gate", time="秋の夜明け",
                                     inherits="outside", states={"traveler": {"props": ["shown"]}})
    project.put_project(snapshot["project"], snapshot["revision"])
    paper["art"]["scene_id"] = "offer"
    project.put_page(first, project.snapshot("p001")["revision"])
    jobs = project.jobs()
    atomic_json(root / "draft-jobs.json", jobs["jobs"])
    for job in jobs["jobs"]:
        path = BASE / art[job["panel_id"]]
        source = "incoming/" + path.name
        shutil.copyfile(path, root / source)
        item = generation(project, dict(action="register", source=source, page_id=job["page_id"],
                          panel_id=job["panel_id"], expected_hash=job["job_hash"]))
        generation(project, dict(action="promote", candidate_id=item["candidate_id"]))
    result = render(project, pdf=True, layers=True)
    print(result["issues"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--first-pass", action="store_true")
    args = parser.parse_args()
    build(args.root, args.first_pass)
