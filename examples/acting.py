"""Rebuild the eight-panel acting study in an empty workspace."""
import argparse
from pathlib import Path
import shutil

from PIL import Image

from examples.edition import revised_pages
from examples.history import prepare
from mangaforge.core import Project, atomic_json
from mangaforge.generation import generation
from mangaforge.render import render


BASE = Path(__file__).parent / "hitotsubu"
ART = {
    "approach": "acting/bank.png", "challenge": "acting/refusal.png",
    "petition": "acting/hand0.png", "reply": "acting/claim.png",
    "pause": "acting/silent.png", "pull": "acting/hand1.png",
    "reveal": "acting/entry.png", "grain": "revised/5.png",
}


def insert(pid, order, rect, actor, scene, shot, composition):
    return {"id": pid, "order": order, "rect": rect, "overlays": [],
            "art": {"characters": [actor], "scene_id": "outside", "scene": scene,
                    "shot": shot, "composition": composition}}


def storyboard():
    first, second = revised_pages()
    approach, challenge = first["panels"]
    reply, reveal, grain = second["panels"]
    approach["rect"][3] = .307
    approach["art"].update(focus=[.5, .98], composition="弥吉は右、左に蔵。川岸は白く飛ばす。")
    approach["overlays"][0].update(text="天保七年、秋。\n川筋の御蔵。", rect=[.828, .06, .135, .54])
    challenge["rect"] = [.384, .365, .561, .262]
    challenge["overlays"][0].update(speaker="guard", rect=[.69, .08, .26, .56],
                                    tail=[.6, .55], text="貸す米など\nないぞ。")
    petition = insert("petition", 3, [.055, .365, .309, .262], "traveler",
                      "袖の願い書を握る。", "手元", "擦り切れた袖の下、紙の上に爪印。")
    reply.update(order=4, rect=[.055, .645, .89, .315])
    reply["overlays"][0].update(speaker="traveler", rect=[.09, .09, .222, .76],
                                text="春に預けた\n村の種籾を\n返せ。", annotations=[
                                    dict(kind="ruby", start=8, base="種籾", reading="たねもみ")])
    for p in (approach, challenge, reply):
        p["art"]["reserved_regions"][0]["rect"] = p["overlays"][0]["rect"]
    # Preserve reserved whitespace when refining the typesetting.
    challenge["overlays"][0].update(rect=[.644, .12, .23, .49], tail=[.535, .58])
    reply["overlays"][0].update(rect=[.102, .19, .221, .54], tail=[.381, .63],
                                 font_scale=1.27, line_spacing=.15)
    first["panels"] = [approach, challenge, petition, reply]

    pause = insert("pause", 1, [.445, .04, .5, .248], "guard",
                   "門番が目を伏せる。", "顔の寄り", "白地に頬の傷と目元。")
    pull = insert("pull", 2, [.055, .04, .37, .248], "guard",
                  "門番が黙って戸を引く。", "手元", "戸の鉄輪を引く手。")
    reveal.update(order=3, rect=[.055, .31, .89, .44], overlays=[])
    reveal["art"]["composition"] = "弥吉は右、門番は左。背後から空の暗い蔵を望む。"
    reveal["art"].pop("reserved_regions")
    grain.update(order=4, rect=[.055, .79, .89, .17])
    second["panels"] = [pause, pull, reveal, grain]
    beats = [
        ("村から一人", "sparse", {"omit": "川岸に俵や食料を置かない。"}),
        ("拒絶", "balanced", {"eyeline": "画面右の弥吉へ。"}),
        ("村を背負う重み", "balanced", {"acting": "指に力が入る。"}),
        ("貸すと返すを逆転", "sparse", {"eyeline": "画面左の門番へ。"}),
        ("門番のためらい", "sparse", {"acting": "目を伏せる。口を結ぶ。"}),
        ("答えるかわりに", "balanced", {}),
        ("返せない理由", "dense", {"omit": "蔵の中に物資を置かない。"}),
        ("余韻", "dense", {}),
    ]
    for p, (purpose, density, fields) in zip(first["panels"] + second["panels"], beats, strict=True):
        p["direction"] = dict(purpose=purpose, density=density, **fields)
    return first, second


def build(root, font):
    prepare(root, font, pages=storyboard())
    project = Project(root)
    for job in project.jobs()["jobs"]:
        source = ART[job["panel_id"]]
        name = "incoming/" + Path(source).name
        shutil.copyfile(BASE / source, root / name)
        item = generation(project, dict(action="register", source=name,
                          page_id=job["page_id"], panel_id=job["panel_id"], expected_hash=job["job_hash"]))
        generation(project, dict(action="promote", candidate_id=item["candidate_id"]))
    result = render(project, pdf=True, layers=True)
    atomic_json(root / "output/workflow.json", result)
    spread = Image.new("RGB", (3200, 2260))
    for i, page in enumerate(result["pages"]):
        with Image.open(root / page["path"]) as im:
            spread.paste(im, ((1-i) * im.width, 0))
    spread.thumbnail((1640, 1160), Image.Resampling.LANCZOS)
    spread.save(root / "output/spread.jpg", quality=93)
    print(result["issues"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--font", type=Path)
    args = parser.parse_args()
    build(args.directory, args.font)
