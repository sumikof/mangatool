from __future__ import annotations
import hashlib
import shutil
import json
from copy import deepcopy
from functools import wraps
import os
from pathlib import Path
import tempfile
from typing import Any

from jsonschema import Draft202012Validator, validators
from PIL import Image, ImageDraw, ImageOps

from .context import continuity_errors, direction_prompt, job_context

SCHEMA_DIR = Path(__file__).parent

class MangaError(Exception):
    def __init__(self, message, issues=None):
        super().__init__(message)
        self.issues=issues

def json_read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MangaError(f"Cannot read {path}: {exc}") from exc

def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
        json.dump(data, fp, ensure_ascii=False, indent=2)
        fp.write("\n")
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)

def digest(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def file_digest(path: Path) -> str:
    if not path.is_file():
        raise MangaError(f"Missing file: {path}")
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else _hash_stream(fp)

def _hash_stream(fp):
    h = hashlib.sha256()
    for data in iter(lambda: fp.read(65536), b""):
        h.update(data)
    return h.hexdigest()

def safe_path(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    if Path(rel).is_absolute() or not p.is_relative_to(root.resolve()):
        raise MangaError(f"Path outside project: {rel}")
    return p

# Pillow coordinates and string offsets require native integers, not 1.0.
ProjectValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", lambda _, v: type(v) is int),
)


def schema_errors(data, schema_file, location):
    schema = json_read(SCHEMA_DIR / schema_file)
    return [{"severity":"error","code":"SCHEMA","location":location + ":" + "/".join(map(str,e.absolute_path)),"message":e.message}
            for e in ProjectValidator(schema).iter_errors(data)]

def rect_valid(rect):
    x,y,w,h=rect
    return w > 0 and h > 0 and x+w <= 1.0000001 and y+h <= 1.0000001

def rect_px(rect, width, height):
    x,y,w,h=rect
    return (round(x*width), round(y*height), round((x+w)*width), round((y+h)*height))

def simple_polygon(points):
    """Check the rasterized vertices. A repeated closing vertex is optional."""
    if points[0] == points[-1]:
        points = points[:-1]
    if len(points) < 3 or len(set(points)) != len(points):
        return False
    edges = list(zip(points, points[1:] + points[:1]))
    if not sum(x * v - y * u for (x, y), (u, v) in edges):
        return False

    def side(a, b, c):
        return (b[0]-a[0]) * (c[1]-a[1]) - (b[1]-a[1]) * (c[0]-a[0])

    for i, (a, b) in enumerate(edges):
        for c, d in edges[i+2:]:
            if a == d:  # first and last share the closing vertex
                continue
            if any(max(a[k], b[k]) < min(c[k], d[k]) or
                   max(c[k], d[k]) < min(a[k], b[k]) for k in (0, 1)):
                continue
            if side(a,b,c) * side(a,b,d) <= 0 and side(c,d,a) * side(c,d,b) <= 0:
                return False
    return True


def panel_mask(panel, width, height):
    x0,y0,x1,y1 = rect_px(panel["rect"], width, height)
    w,h=x1-x0,y1-y0
    mask=Image.new("L",(w,h),0)
    points=[(round(x*(w-1)),round(y*(h-1))) for x,y in panel.get("polygon", [[0,0],[1,0],[1,1],[0,1]])]
    ImageDraw.Draw(mask).polygon(points,fill=255)
    return (x0,y0,x1,y1),mask,points

def init_project(root: Path, title: str):
    root=root.resolve()
    root.mkdir(parents=True,exist_ok=True)
    if (root/"project.json").exists():
        raise MangaError("project.json already exists; refusing to overwrite")
    data={
        "schema_version":1,"title":title,
        "canvas":{"width":1600,"height":2260,"dpi":300,"font":"auto","paper":"#ffffff"},
        "style":{"positive":"Original monochrome historical seinen manga. Hand-drawn pen linework, expressive irregular ink hatching, restrained realism, grounded anatomy, varied faces and natural asymmetry.","negative":"No lettering, speech balloons, comic panel frames, logos, signatures, plastic skin, repetitive faces, excessive beauty filters or photorealism.","references":[]},
        "characters":{
            "traveler":{"description":"Young adult traveler, weathered face, short unkempt dark hair, simple worn cloth robe, distinctive split eyebrow. Consistent proportions and costume.","references":[]},
            "guard":{"description":"Older alert gate guard, broad face, narrow eyes and practical era-appropriate clothing. Distinct from traveler.","references":[]}
        },
        "pages":["pages/p001.json"]
    }
    page={"id":"p001","note":"Example of right-to-left Japanese page reading flow.","panels":[
      {"id":"a","order":1,"rect":[.055,.04,.89,.32],"art":{"scene":"A lone traveler approaches a distant settlement and gate.","shot":"Wide establishing shot","composition":"Traveler small near lower right. Sky and negative space at upper left reserved for narration.","characters":["traveler"],"continuity":"Early morning, cloudy. Same robe throughout page.","reserved_regions":[{"rect":[.055,.07,.24,.42],"purpose":"Narration area: low-detail sky"}]},"overlays":[
        {"id":"n1","kind":"caption","rect":[.055,.07,.24,.42],"text":"夜明け前、\n街はまだ眠っていた。","direction":"vertical"}]},
      {"id":"b","order":2,"rect":[.53,.38,.415,.29],"art":{"scene":"The guard turns toward the traveler.","shot":"Medium close-up","composition":"Guard's face on left-center. Leave clean space at top right for a balloon.","characters":["guard"],"reserved_regions":[{"rect":[.52,.05,.43,.50],"purpose":"Speech balloon: unobtrusive background"}]},"overlays":[
        {"id":"s1","kind":"speech","rect":[.52,.05,.43,.50],"text":"止まれ。\n何者だ？","tail":[.42,.65]}]},
      {"id":"c","order":3,"rect":[.055,.38,.45,.29],"art":{"scene":"The traveler raises his head, meeting the guard's gaze.","shot":"Medium close-up","composition":"Face center-right. Negative space on left, unobtrusive background.","characters":["traveler"],"reserved_regions":[{"rect":[.05,.06,.43,.49],"purpose":"Speech balloon: unobtrusive background"}]},"overlays":[
        {"id":"s2","kind":"speech","rect":[.05,.06,.43,.49],"text":"旅の者です。","tail":[.58,.62]}]},
      {"id":"d","order":4,"rect":[.055,.69,.89,.27],"art":{"scene":"A heavy wooden gate stands closed before them.","shot":"Low-angle gate view","composition":"Gate centered; quiet tension. No dialogue.","characters":[]},"overlays":[]}
    ]}
    atomic_json(root/"project.json",data)
    atomic_json(root/"pages/p001.json",page)
    (root/"references").mkdir(exist_ok=True)
    (root/"assets").mkdir(exist_ok=True)
    (root/"output").mkdir(exist_ok=True)
    return {"project":str(root),"created":["project.json","pages/p001.json"],"next":["jobs","attach","render"]}

def serialized_write(method):
    """Serialize cooperating writers and compare revisions against fresh disk state."""
    @wraps(method)
    def write(self, *args, **kwargs):
        lock = self.root / ".mangaforge.lock"
        try:
            lock.mkdir()
        except FileExistsError as exc:
            raise MangaError("Project busy. Retry after the writer exits. After a crash, "
                             "verify no writers are active before removing .mangaforge.lock.") from exc
        try:
            self._reload()
            return method(self, *args, **kwargs)
        finally:
            lock.rmdir()
    return write


class Project:
    def __init__(self, root: str | Path):
        self.root=Path(root).resolve()
        self._reload()

    def _reload(self):
        self.data=json_read(self.root/"project.json")
        errors=schema_errors(self.data,"project.schema.json","project.json")
        if errors:
            raise MangaError("JSON schema validation failed",errors)
        self.pages={}
        self.page_paths={}
        for rel in self.data["pages"]:
            page=json_read(safe_path(self.root,rel))
            errors=schema_errors(page,"page.schema.json",rel)
            if errors:
                raise MangaError("JSON schema validation failed",errors)
            if page["id"] in self.pages:
                raise MangaError(f"Duplicate page id: {page['id']}")
            self.pages[page["id"]]=page
            self.page_paths[page["id"]]=rel

    def selected(self, page_id=None):
        if page_id is not None and page_id not in self.pages:
            raise MangaError(f"Unknown page: {page_id}")
        return [self.pages[page_id]] if page_id else list(self.pages.values())

    def snapshot(self,page_id=None):
        if page_id is not None:
            page=self.selected(page_id)[0]
            return {"page":deepcopy(page),"revision":digest(page),"path":self.page_paths[page_id]}
        return {"project":deepcopy(self.data),"revision":digest(self.data),"pages":[{"id":k,"path":self.page_paths[k],"revision":digest(v)} for k,v in self.pages.items()]}

    @serialized_write
    def put_page(self,page,expected_revision=None):
        errors=schema_errors(page,"page.schema.json","page")
        if errors: raise MangaError("JSON schema validation failed",errors)
        pid=page["id"]
        old=self.pages.get(pid)
        from .review import ensure_unlocked
        if old is None:
            ensure_unlocked(self)
        else:
            ensure_unlocked(self, pid)
        if old is not None and (not expected_revision or expected_revision!=digest(old)):
            raise MangaError("Page revision mismatch; read the current page before editing")
        if old is None and expected_revision is not None:
            raise MangaError("Cannot create a page with an existing revision")
        rel=self.page_paths.get(pid,f"pages/{pid}.json")
        path=safe_path(self.root,rel)
        if old is None and path.exists():
            raise MangaError(f"Untracked page already exists: {rel}")
        self.pages[pid]=page
        result=self.validate(pid)
        if not result["ok"]:
            if old is not None: self.pages[pid]=old
            else: del self.pages[pid]
            raise MangaError("Page validation failed",result["issues"])
        atomic_json(path,page)
        if old is None:
            self.page_paths[pid]=rel
            self.data["pages"].append(rel)
            try: atomic_json(self.root/"project.json",self.data)
            except Exception:
                path.unlink(missing_ok=True)
                raise
        return {"page_id":pid,"path":rel,"revision":digest(page),"issues":result["issues"]}

    @serialized_write
    def put_project(self,data,expected_revision):
        from .review import ensure_unlocked
        ensure_unlocked(self)
        errors=schema_errors(data,"project.schema.json","project")
        if errors: raise MangaError("JSON schema validation failed",errors)
        if not expected_revision or expected_revision!=digest(self.data):
            raise MangaError("Project revision mismatch; read current project before editing")
        if set(data["pages"])!=set(self.data["pages"]):
            raise MangaError("Use put-page for new pages; project update can reorder existing pages")
        old=self.data
        self.data=data
        result=self.validate()
        if not result["ok"]:
            self.data=old
            raise MangaError("Project validation failed",result["issues"])
        atomic_json(self.root/"project.json",data)
        return {"revision":digest(data),"issues":result["issues"]}

    def references(self, panel, extra_refs=None):
        if extra_refs is None:
            _, extra_refs = job_context(self.data, panel["art"])
        refs=list(self.data["style"]["references"])
        for cid in panel["art"]["characters"]:
            if cid not in self.data["characters"]:
                raise MangaError(f"Unknown character: {cid}")
            refs += self.data["characters"][cid]["references"]
        refs += panel["art"].get("references",[])
        refs.extend(extra_refs)
        return [{"path":rel,"sha256":file_digest(safe_path(self.root,rel))} for rel in dict.fromkeys(refs)]

    def job(self, page, panel):
        art=panel["art"]
        context, extra_refs = job_context(self.data, art)
        refs=self.references(panel, extra_refs)
        cast={c:self.data["characters"][c]["description"] for c in art["characters"]}
        style=self.data["style"]
        cw,ch=self.data["canvas"]["width"],self.data["canvas"]["height"]
        _,_,rw,rh=panel["rect"]
        ratio=round(rw*cw/(rh*ch),5) if rh>0 else 0
        prompt="\n".join([
          "Create ONE original manga panel as a full-bleed illustration. No panel border. No text, symbols, lettering, speech bubbles, captions, sound effects or watermarks. Reserve explicitly requested negative space.",
          f"STYLE: {style['positive']}",
          f"AVOID: {style['negative']}",
          f"SCENE: {art['scene']}",f"SHOT: {art['shot']}",f"COMPOSITION: {art['composition']}",
          f"CONTINUITY: {art.get('continuity','')}",
          "RESERVED ART REGIONS (normalized x,y,w,h; top-left origin): "+json.dumps(art.get("reserved_regions",[]),ensure_ascii=False),
          "CHARACTER IDENTITIES: "+json.dumps(cast,ensure_ascii=False),
          f"TARGET ASPECT RATIO (width/height): {ratio}",
          "Use supplied reference images for identity and visual direction; keep characters distinct."
        ])
        if context:
            prompt += "\nCONTINUITY SETTING: " + json.dumps(context, ensure_ascii=False, sort_keys=True)
        if instructions := direction_prompt(panel.get("direction", {})):
            prompt += "\n" + instructions
        spec={"prompt":prompt,"references":refs,"aspect_ratio":ratio}
        fp=digest(spec)
        path=f"assets/{page['id']}/{panel['id']}.png"
        metadata=f"assets/{page['id']}/{panel['id']}.json"
        status="missing"
        img=safe_path(self.root,path); meta=safe_path(self.root,metadata)
        checksum = file_digest(img) if img.is_file() else None
        if img.exists():
            status="untracked"
            if meta.exists():
                try:
                    record=json_read(meta)
                    if record.get("job_hash") != fp: status="stale"
                    elif record.get("asset_sha256") != checksum: status="modified"
                    else: status="ready"
                except (MangaError, AttributeError): status="untracked"
        return {"page_id":page["id"],"panel_id":panel["id"],"order":panel["order"],"asset_path":path,"asset_sha256":checksum,"job_hash":fp,"status":status,**spec}

    def jobs(self,page_id=None, all_jobs=False):
        jobs=[self.job(page,p) for page in self.selected(page_id) for p in sorted(page["panels"],key=lambda p:p["order"])]
        return {"project":str(self.root),"count":len(jobs if all_jobs else [j for j in jobs if j["status"]!="ready"]),"jobs":jobs if all_jobs else [j for j in jobs if j["status"]!="ready"]}

    @serialized_write
    def attach(self,page_id,panel_id,source,expected_hash=None,replace_sha256=None):
        from .review import ensure_unlocked
        ensure_unlocked(self, page_id)
        page=self.selected(page_id)[0]
        matches=[p for p in page["panels"] if p["id"]==panel_id]
        if len(matches)!=1: raise MangaError(f"Unknown or duplicate panel: {page_id}/{panel_id}")
        job=self.job(page,matches[0])
        if expected_hash is not None and expected_hash!=job["job_hash"]:
            raise MangaError("Job changed since generation; regenerate or review before attaching")
        target=safe_path(self.root,job["asset_path"])
        current = file_digest(target) if target.exists() else None
        if current != replace_sha256 or (current and not expected_hash):
            raise MangaError("Review existing artwork and supply current replace_sha256 and job hash from jobs --all")
        target.parent.mkdir(parents=True,exist_ok=True)
        try:
            with Image.open(source) as opened:
                img=ImageOps.exif_transpose(opened).convert("RGB")
                if img.width < 32 or img.height < 32: raise MangaError("Image too small")
                with tempfile.NamedTemporaryFile(suffix=".png",dir=target.parent,delete=False) as fp: tmp=Path(fp.name)
                try:
                    img.save(tmp,format="PNG")
                    if current:
                        archive = safe_path(self.root, f"history/{page_id}/{panel_id}/{current}.png")
                        archive.parent.mkdir(parents=True, exist_ok=True)
                        if not archive.exists():
                            shutil.copyfile(target, archive)
                        if file_digest(archive) != current:
                            raise MangaError("Archive mismatch. Check history before replacing artwork.")
                    os.replace(tmp,target)
                finally: tmp.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            raise MangaError(f"Cannot import image: {exc}") from exc
        atomic_json(target.with_suffix(".json"),{"job_hash":job["job_hash"],"asset_sha256":file_digest(target),"width":img.width,"height":img.height})
        return {"page_id":page_id,"panel_id":panel_id,"asset_path":job["asset_path"],"job_hash":job["job_hash"],"status":"ready"}

    def _proof_job(self, page, panel, candidate):
        job = self.job(page, panel)
        if candidate and (page["id"], panel["id"]) == (candidate["page_id"], candidate["panel_id"]):
            return dict(job, asset_path=candidate["path"], status="candidate")
        return job

    def validate(self, page_id=None, require_assets=False, *, _candidate=None):
        from .render import find_font, inspect_overlay, covered_labels
        issues=continuity_errors(self.data)
        def add(severity,code,loc,msg): issues.append({"severity":severity,"code":code,"location":loc,"message":msg})
        cw,ch=self.data["canvas"]["width"],self.data["canvas"]["height"]
        try: font=find_font(self)
        except MangaError as e: font=None;add("error","FONT","project.json",str(e))
        for page in self.selected(page_id):
            seen_ids=set();orders=set()
            # Downsample occupancy masks for inexpensive polygon intersection tests.
            sw,sh=round(cw/4),round(ch/4)
            occupancy=Image.new("L",(sw,sh),0)
            for p in page["panels"]:
                loc=f"{page['id']}/{p['id']}"
                if p["id"] in seen_ids: add("error","DUPLICATE_PANEL",loc,"Duplicate panel id")
                if p["order"] in orders: add("error","DUPLICATE_ORDER",loc,"Duplicate reading order")
                seen_ids.add(p["id"]);orders.add(p["order"])
                if not rect_valid(p["rect"]):
                    add("error","PANEL_BOUNDS",loc,"Panel rect exceeds page or is empty");continue
                left,top,right,bottom = rect_px(p["rect"],cw,ch)
                pw,ph = right-left,bottom-top
                if pw<40 or ph<40:
                    add("error","PANEL_SIZE",loc,"Panel is too small");continue
                box,mask,_=panel_mask(p,sw,sh)
                if mask.getbbox() is None:
                    add("error","PANEL_MASK",loc,"Panel polygon is empty");continue
                from PIL import ImageChops
                overlap=ImageChops.multiply(occupancy.crop(box),mask)
                if overlap.getbbox():
                    add("error","PANEL_OVERLAP",loc,"Panel overlaps another panel")
                occupancy.paste(255,box,mask)
                for region in p["art"].get("reserved_regions",[]):
                    if not rect_valid(region["rect"]): add("error","ART_REGION",loc,"Reserved art region exceeds panel or is empty")
                try:
                    j=self._proof_job(page,p,_candidate)
                    if j["status"] not in ("ready", "candidate"): add("error" if require_assets else "warning","ASSET_"+j["status"].upper(),loc,"Artwork "+j["status"])
                    else:
                        with Image.open(safe_path(self.root,j["asset_path"])) as source:
                            if source.width < pw or source.height < ph:
                                add("warning","ASSET_UPSCALE",loc,
                                    f"{source.width}x{source.height} source for {pw}x{ph} panel. Review print resolution.")
                except OSError as e: add("error","ASSET_READ",loc,str(e))
                except MangaError as e: add("error","REFERENCE",loc,str(e))
                seen_overlays=set()
                _, local_mask,points=panel_mask(p,cw,ch)
                if "polygon" in p and not simple_polygon(points):
                    add("error","PANEL_POLYGON",loc,"Use a non-empty polygon without crossings or duplicate vertices")
                    continue
                pw,ph=local_mask.size
                zones = []
                for zone in p.get("keep_clear", []):
                    box = rect_px(zone["rect"], pw, ph)
                    if not rect_valid(zone["rect"]) or box[0] >= box[2] or box[1] >= box[3]:
                        add("error", "KEEP_CLEAR_BOUNDS", loc, f"Check keep_clear area: {zone['label']}")
                    else:
                        zones.append((zone["label"], box))
                overlay_rects=[]
                for o in p["overlays"]:
                    oloc=f"{loc}/{o['id']}"
                    if o["id"] in seen_overlays: add("error","DUPLICATE_OVERLAY",oloc,"Duplicate overlay id")
                    seen_overlays.add(o["id"])
                    if "speaker" in o and o["speaker"] not in self.data["characters"]:
                        add("error", "UNKNOWN_SPEAKER", oloc,
                            f"Unknown speaker {o['speaker']!r}. Use an ID from project.characters.")
                    if not rect_valid(o["rect"]):
                        add("error","OVERLAY_BOUNDS",oloc,"Overlay rect exceeds panel or is empty");continue
                    if o.get("rotation",0) and o["kind"]!="sfx": add("error","ROTATION",oloc,"Rotation is supported only for sfx")
                    if "tail" in o and o["kind"] not in ("speech","thought","shout"): add("warning","TAIL_IGNORED",oloc,"This kind does not support tails")
                    if "tail" in o:
                        tx,ty=o["tail"]
                        if local_mask.getpixel((min(pw-1,round(tx*pw)),min(ph-1,round(ty*ph))))==0:
                            add("error","TAIL_CLIPPED",oloc,"Tail tip is outside the panel polygon")
                    b=rect_px(o["rect"],pw,ph)
                    if b[0] >= b[2] or b[1] >= b[3]:
                        add("error","OVERLAY_SIZE",oloc,"Overlay has zero pixel area. Enlarge its rect.")
                        continue
                    if local_mask.crop(b).getextrema()[0]==0:
                        add("warning","OVERLAY_CLIPPED",oloc,"Overlay bounding box crosses panel polygon; check preview")
                    for other,pr in overlay_rects:
                        if max(b[0],pr[0])<min(b[2],pr[2]) and max(b[1],pr[1])<min(b[3],pr[3]):
                            add("warning","OVERLAY_OVERLAP",oloc,f"Overlap with {other}; review preview")
                    overlay_rects.append((o["id"],b))
                    if font:
                        try:
                            metrics=inspect_overlay(o,pw,ph,font,cw)
                            if not metrics["fits"]: add("error","TEXT_OVERFLOW",oloc,"Text cannot fit minimum font; enlarge rect or shorten text")
                            elif zones:
                                for label in covered_labels(o,pw,ph,font,cw,zones,local_mask):
                                    add("error","ART_OCCLUDED",oloc,f"Move lettering or tail off {label}")
                        except (MangaError,OSError,ValueError) as e: add("error","TEXT_LAYOUT",oloc,str(e))
            if orders != set(range(1,len(page["panels"])+1)): add("warning","READING_ORDER",page["id"],"Reading order is not contiguous")
        return {"ok":not any(i["severity"]=="error" for i in issues),"issues":issues}
