"""Rebuild the ferry story from separately addressable external panels."""
import argparse
from pathlib import Path
import shutil

from mangaforge.core import Project, atomic_json
from mangaforge.flow import editorial_flow
from mangaforge.render import render

BASE = Path(__file__).parent / "ferry"
G, S = "genroku", "sayo"
B = [G, S]


def line(speaker, text, rect, tail=None, kind="speech", scale=1.28):
    data = dict(id="voice", text=text, kind=kind, rect=rect, font_scale=scale)
    if speaker:
        data["speaker"] = speaker
    if tail:
        data["tail"] = tail
    if kind == "speech" and speaker == S:
        data["contour"] = "soft"
    return data


def row(y, height):
    return [.05, y, .9, height]


def cut(index, rect, cast, purpose, shot, action, voice=None, density="balanced", focus=(.5,.5)):
    location = "hut" if index <= 7 else "bank" if index in (18,19,20,23,24) else "river"
    art = dict(characters=cast, scene_id=location, scene=action, shot=shot,
               composition=action, focus=list(focus))
    if voice:
        art["reserved_regions"] = [dict(rect=voice["rect"], purpose="写植のための空き")]
    panel = dict(id=f"c{index:02d}", rect=rect, art=art, overlays=[voice] if voice else [],
                direction=dict(purpose=purpose, density=density))
    if index in (2, 8, 14, 16):
        face = {2: [.295,.32,.149,.228], 8: [.453,.285,.11,.14],
                14: [.14,.26,.16,.22], 16: [.36,.206,.135,.2]}[index]
        panel["keep_clear"] = [dict(label="おさよの目" if index == 16 else "源六の顔",rect=face)]
    return panel


def boards():
    return [
        [cut(1,row(.052,.411),[S],"川幅を覚えさせる","遠景","空を広く、右に山、左に小屋",
             line(None,"客ひとり",[.72,.06,.19,.65],kind="caption",scale=2),"dense"),
         cut(2,[.05,.49,.9,.477],B,"父は手を止めない","屋内の引き","入口の娘と左手前の父",
             line(S,"ただいま。",[.533,.084,.148,.473],[.765,.33]),focus=(0,.5))],
        [cut(3,row(.047,.37),[S],"声を掛け直す","胸像","左を向き口角だけを上げる",
             line(S,"母さんの法事に\n間に合った？",[.647,.08,.297,.81],[.49,.54]),"sparse"),
         cut(4,row(.44,.274),[G],"再会を喜んでいいのか","目元","片眉だけ上げる",
             line(G,"五年も\nほっといて。",[.04,.05,.23,.89],[.39,.73]),"sparse",(.5,.48)),
         cut(5,row(.741,.216),[G],"返事の代わりに手を出す","手元","空の掌",
             line(G,"一文。",[.75,.04,.19,.51]),"sparse")],
        [cut(6,[.544,.049,.406,.37],[S],"娘に戻れない","反応","首を傾ける",
             line(S,"あたしからも？",[.025,.045,.27,.88],[.425,.52]),"sparse",(.32,.5)),
         cut(7,[.05,.049,.475,.37],[G],"一度目の一文","手元","掌の穴あき銭",density="sparse"),
         cut(8,row(.478,.445),B,"距離を置いて座る","横からの引き","父が左の艫に立ち、娘は右を向く",
             line(G,"揺れるぞ。",[.205,.052,.17,.395],[.412,.33]),"dense")],
        [cut(9,row(.045,.35),[G],"異変の予兆","中景","力んで櫓を押す"),
         cut(10,[.516,.416,.434,.223],[G],"指が言うことをきかない","手元","指が震えて櫓から離れる",density="sparse",focus=(.5,.5)),
         cut(11,[.05,.416,.446,.223],[],"制御を失う","水面","櫓先が跳ねる"),
         cut(12,row(.658,.302),[S],"めくり前の危機","胸像","急に左を向く",
             line(S,"父ちゃん！",[.731,.05,.225,.72],[.54,.53],"shout"),"sparse",(.5,.18))],
        [cut(13,row(.045,.475),B,"動くのが先","二人","娘が櫓を受け止める"),
         cut(14,row(.55,.395),B,"いつもの親子に戻る","中景","左で指さす父、右で櫓を持つ娘",
             line(G,"腰を\n落とせ！",[.326,.019,.183,.364],[.306,.423]))],
        [cut(22,row(.045,.207),B,"回ってしまう","俯瞰","水面に丸い航跡",
             line(G,"逆だ、逆。",[.067,.065,.175,.694],[.295,.47]),"sparse",(.5,.88)),
         cut(16,[.485,.273,.465,.253],[S],"負けん気","寄り","歯を食いしばる",
             line(S,"うるさいな。",[.02,.04,.214,.86],[.294,.64]),"sparse",(.0,.53)),
         cut(30,[.05,.273,.411,.253],[S],"手が思い出す","手元","両手で櫓を押し込む"),
         cut(15,row(.548,.411),B,"櫓が水をつかむ","全景","右に娘、左に父。舟が走る",density="dense",focus=(.5,.8))],
        [cut(17,row(.045,.2),[G],"父が黙る","目元","目を細める",density="sparse",focus=(.5,.42)),
         cut(18,row(.269,.399),B,"距離の回収","遠景","石段と灯籠を目印に着岸"),
         cut(19,row(.695,.258),B,"めくり前に一文が戻る","手元","父が娘の掌に銭を置く",density="sparse",focus=(.5,.67))],
        [cut(20,row(.045,.393),B,"舟賃の意味が反転する","二人","娘が掌を見下ろし父はそっぽを向く",
             line(G,"客は俺だ。",[.426,.04,.16,.59],[.345,.52]),"sparse"),
         cut(23,row(.459,.191),[S],"こらえきれない","寄り","娘が吹き出す",density="sparse",focus=(.5,.46)),
         cut(24,row(.684,.276),B,"二人で働く","背中の引き","灯籠の下で並んで綱を結ぶ",focus=(.5,.73))]
    ]


def build(root):
    if root.exists() and any(root.iterdir()):
        raise SystemExit("Use a fresh directory.")
    (root / "pages").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BASE / "source.txt",root / "source.txt")
    pages = []
    for i, panels in enumerate(boards(),1):
        for order, panel in enumerate(panels,1):
            panel["order"] = order
        pid = f"p{i:03d}"
        pages.append(f"pages/{pid}.json")
        atomic_json(root / pages[-1], dict(id=pid,panels=panels))
    locations = dict(hut="渡し小屋",river="川の中ほど",bank="対岸の杭")
    data = dict(schema_version=1,title="客ひとり",pages=pages,
                canvas=dict(width=740,height=1040,dpi=180,font="auto"),
                style=dict(positive="墨の強弱と紙白、二値の影、網点は遠山だけ",negative="写真調、過剰な斜線",references=[]),
                characters={G:dict(description="源六。白鉢巻、太い白眉、黒い着物の老船頭",references=[]),
                            S:dict(description="おさよ。二本線の袖、黒帯、低い髷の成人女性",references=[])},
                continuity=dict(version=1,work_id="ferry",chapters=dict(main="渡し"),episodes=dict(e1=dict(chapter_id="main",title="客ひとり")),
                                locations=locations,scenes={k:dict(episode_id="e1",location_id=k,time="暮れ前") for k in locations}))
    atomic_json(root / "project.json", data)
    project = Project(root)
    render(project, draft=True, _destination="draft")
    jobs = project.jobs()["jobs"]
    atomic_json(root / "jobs.json",jobs)
    for j in jobs:
        key = j["panel_id"][1:]
        asset = {"02":"31", "10":"29", "14":"26", "18":"27", "24":"28"}.get(key,key)
        project.attach(j["page_id"],j["panel_id"],BASE/"art"/(asset+".png"),j["job_hash"])
    proof = render(project,pdf=True,layers=True)
    print(proof["issues"])
    flow = editorial_flow(project,sheet=True)
    atomic_json(root / "flow.json",flow)
    shutil.copyfile(root/flow["sheet"],root/"overview.png")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    build(parser.parse_args().root)
