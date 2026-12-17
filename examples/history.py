"""Run python -m examples.history NEW_DIR --draft-only, then supply incoming/1.png
through 5.png and repeat without --draft-only. A dedicated disposable project is
required. The numbered inputs are the four panels in order and a revision of #4.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil

from mangaforge.core import Project, atomic_json, file_digest, init_project, json_read
from mangaforge.render import render


SOURCE = """一粒
天保七年、凶作の秋。明け方、村の使いの弥吉が川筋の御蔵を訪ねた。
袖には村中の爪印を集めた願い書。門番に追い返されかけた弥吉は、
米を借りに来たのではない、春に預けた種籾を返せと言った。
門番は黙って戸を引いた。板の隙間に一粒、籾が残っていた。
"""


def panel(pid, order, rect, scene_id, cast, scene, shot, composition, overlay):
    return {
        "id": pid, "order": order, "rect": rect,
        "art": {
            "scene_id": scene_id, "characters": cast, "scene": scene,
            "shot": shot, "composition": composition,
            "reserved_regions": [{"rect": overlay["rect"], "purpose": "余白。文字は描かない"}],
        },
        "overlays": [overlay],
    }


def storyboard():
    # The page turn separates the guard's challenge from the petitioner's reply.
    approach = panel(
        "approach", 1, [.055, .04, .89, .48], "outside", ["traveler"],
        "弥吉が川沿いの御蔵へ歩く。", "遠景", "人物を左下、右上は朝靄。",
        {"id": "date", "kind": "caption", "rect": [.81, .07, .13, .41],
         "text": "天保七年、秋。\n川筋の御蔵。"})
    challenge = panel(
        "challenge", 2, [.055, .54, .89, .42], "outside", ["guard"],
        "苛立った門番が弥吉を制する。", "顔の寄り", "門番は中央左、右を向く。",
        {"id": "refusal", "kind": "speech", "rect": [.72, .08, .22, .51],
         "tail": [.61, .61], "text": "貸す米など\nないぞ。"})
    reply = panel(
        "reply", 1, [.055, .04, .89, .38], "outside", ["traveler"],
        "弥吉が門番を見据える。", "切り返しの胸像", "弥吉は中央右、左を向く。",
        {"id": "claim", "kind": "speech", "rect": [.055, .08, .24, .66],
         "tail": [.41, .6], "text": "預けた種籾を\n返してくれ。"})
    reveal = panel(
        "reveal", 2, [.055, .44, .89, .52], "inside", ["guard", "traveler"],
        "戸が開き、空の蔵が露わになる。", "広角", "二人の背中は逆光、左に深い闇。",
        {"id": "door", "kind": "sfx", "rect": [.07, .12, .14, .4],
         "rotation": -12, "font_scale": 1.6, "text": "ギィ…"})
    return [{"id": "p001", "panels": [approach, challenge]},
            {"id": "p002", "panels": [reply, reveal]}]


def prepare(root, font, pages=None):
    if root.exists() and any(p.name != "incoming" for p in root.iterdir()):
        raise SystemExit("Use a new directory containing at most incoming/")
    init_project(root, "一粒")
    (root / "incoming").mkdir(exist_ok=True)
    (root / "source.txt").write_text(SOURCE, encoding="utf-8")
    project = Project(root)
    data = deepcopy(project.data)
    if font:
        local = "font" + font.suffix
        shutil.copyfile(font, root / local)
        data["canvas"]["font"] = local
    data["characters"]["traveler"]["description"] = "弥吉。若い農民。黒い髷、片眉に傷。"
    data["characters"]["guard"]["description"] = "年配の門番。角張った広い顔、細い目、大小の刀。"
    data["continuity"] = {
        "version": 1, "work_id": "hitotsubu",
        "chapters": {"ch1": "飢饉"},
        "episodes": {"ep1": {"chapter_id": "ch1", "title": "一粒"}},
        "locations": {"gate": "江戸後期、川沿いの御蔵の門", "floor": "板張りの蔵の中"},
        "outfits": {"robe": "継ぎの当たった木綿の着物"},
        "props": {"petition": "袖の中の願い書"},
        "scenes": {
            sid: {"episode_id": "ep1", "location_id": loc, "time": "秋の夜明け",
                  "states": {"traveler": {"outfit_id": "robe", "props": ["petition"],
                                          "emotion": emotion}}}
            for sid, loc, emotion in [("outside", "gate", "決意"), ("inside", "floor", "呆然")]
        },
    }
    project.put_project(data, project.snapshot()["revision"])
    first, second = pages or storyboard()
    project.put_page(first, project.snapshot("p001")["revision"])
    project.put_page(second)
    draft = render(project, draft=True)
    for result in draft["pages"]:
        path = root / result["path"]
        path.rename(path.with_suffix(".draft.png"))
    atomic_json(root / "draft-jobs.json", project.jobs()["jobs"])


def asset_hashes(project):
    return {j["asset_path"]: file_digest(project.root / j["asset_path"])
            for j in project.jobs(all_jobs=True)["jobs"]}


def finish(root):
    project = Project(root)
    jobs = json_read(root / "draft-jobs.json")
    if (list(project.pages.values()) != storyboard() or len(jobs) != 4
            or jobs != project.jobs(all_jobs=True)["jobs"]
            or any(j["status"] != "missing" for j in jobs)):
        raise SystemExit("Draft changed or already processed. Use a new directory.")
    sources = [root / "incoming" / f"{n}.png" for n in range(1, 6)]
    if not all(p.is_file() for p in sources):
        raise SystemExit("Supply incoming/1.png through incoming/5.png")
    for job, source in zip(jobs, sources):
        project.attach(job["page_id"], job["panel_id"], source, job["job_hash"])
    before = asset_hashes(project)
    original = render(project, "p002")
    (root / "output/p002.png").rename(root / "output/p002.before.png")

    page = deepcopy(project.pages["p002"])
    page["panels"][0]["overlays"][0]["text"] = "春に預けた\n種籾を返せ。"
    project.put_page(page, project.snapshot("p002")["revision"])
    if project.jobs()["jobs"] or asset_hashes(project) != before:
        raise RuntimeError("Dialogue edit invalidated artwork")
    revised = render(project, "p002")
    if original["pages"][0]["sha256"] == revised["pages"][0]["sha256"]:
        raise RuntimeError("Dialogue change missing from composite")

    page = deepcopy(project.pages["p002"])
    page["panels"][1]["art"]["shot"] = "床すれすれから手前の板の隙間の籾一粒を大写しに。"
    project.put_page(page, project.snapshot("p002")["revision"])
    pending = project.jobs()["jobs"]
    if [(j["page_id"], j["panel_id"], j["status"]) for j in pending] != [("p002", "reveal", "stale")]:
        raise RuntimeError("Expected exactly one stale panel")
    job = pending[0]
    atomic_json(root / "revision-job.json", job)
    project.attach("p002", "reveal", sources[-1], job["job_hash"], job["asset_sha256"])
    project = Project(root)
    after = asset_hashes(project)
    if [name for name in before if before[name] != after[name]] != [job["asset_path"]]:
        raise RuntimeError("Only the last image should change")
    checks = project.validate(require_assets=True)
    if not checks["ok"]:
        raise RuntimeError(checks["issues"])
    result = render(project, layers=True, pdf=True)
    atomic_json(root / "output/workflow.json", {
        "before": before, "after": after, "validation": checks,
        "visual_review": "pending", "export": result,
    })
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--font", type=Path, help="Japanese font to copy during initialization")
    parser.add_argument("--draft-only", action="store_true")
    args = parser.parse_args()
    if not (args.directory / "draft-jobs.json").exists() or args.draft_only:
        prepare(args.directory, args.font)
    if not args.draft_only:
        print(json.dumps(finish(args.directory), ensure_ascii=False, indent=2))
