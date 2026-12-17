"""Rebuild the revised proof from external candidates. Review before approving."""
import argparse
from pathlib import Path
import shutil

from examples.history import prepare, storyboard
from mangaforge.core import Project, atomic_json
from mangaforge.generation import generation
from mangaforge.render import render


def revised_pages():
    first, second = storyboard()
    approach, challenge = first["panels"]
    approach["rect"][3] = .45
    challenge["rect"] = [.055, .51, .89, .45]
    approach["overlays"][0]["annotations"] = [
        dict(kind="ruby", start=0, base="天保", reading="てんぽう")]
    reply, reveal = second["panels"]
    reply["rect"][3] = .321
    reply["art"]["focus"] = [.5, .2]
    reply["overlays"][0].update(text="春に預けた\n種籾を返せ。", annotations=[
        dict(kind="ruby", start=6, base="種籾", reading="たねもみ")])
    reveal["rect"] = [.055, .381, .89, .37]
    second["panels"].append({
        "id": "grain", "order": 3, "rect": [.055, .771, .89, .189],
        "art": {"characters": [], "scene_id": "inside", "scene": "板の隙間に籾が一粒。",
                "shot": "床板の接写", "composition": "中央の継ぎ目に小さな一粒。"},
        "overlays": []})
    return [first, second]


def build(root, font):
    prepare(root, font, pages=revised_pages())
    project = Project(root)
    candidates = []
    for i, job in enumerate(project.jobs()["jobs"], 1):
        name = f"incoming/{i}.png"
        shutil.copyfile(Path(__file__).parent / "hitotsubu" / "revised" / f"{i}.png", root / name)
        candidate = generation(project, dict(action="register", source=name,
            page_id=job["page_id"], panel_id=job["panel_id"], expected_hash=job["job_hash"]))
        candidates.append(candidate["candidate_id"])
    for cid in candidates:
        generation(project, dict(action="promote", candidate_id=cid))
    proof = render(project, layers=True, pdf=True)
    atomic_json(root / "output/workflow.json", {"candidates": candidates, "proof": proof})
    print(proof["issues"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--font", type=Path)
    args = parser.parse_args()
    build(args.directory, args.font)
