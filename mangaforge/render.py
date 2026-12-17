from __future__ import annotations
import math
import unicodedata
from pathlib import Path
import subprocess
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter, ImageChops, features
from .core import MangaError, safe_path, rect_px, panel_mask, atomic_json, file_digest

def find_font(project):
    configured=project.data["canvas"]["font"]
    if configured!="auto":
        p=safe_path(project.root,configured)
        if not p.is_file(): raise MangaError(f"Font not found: {configured}")
        return p
    candidates=[
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "C:/Windows/Fonts/YuGothM.ttc",
        "C:/Windows/Fonts/meiryo.ttc"
    ]
    for candidate in candidates:
        if Path(candidate).is_file(): return Path(candidate)
    try:
        result=subprocess.run(["fc-match","-f","%{file}","Noto Sans CJK JP:lang=ja"],capture_output=True,text=True,timeout=3,check=True)
        p=Path(result.stdout)
        if p.is_file(): return p
    except (OSError,subprocess.SubprocessError): pass
    raise MangaError("Japanese font not found. Copy a Japanese TTF/OTF/TTC into the project and set canvas.font to its relative path.")

def _font(path, size, vertical):
    if vertical and not features.check("raqm"):
        raise MangaError("Vertical Japanese composition requires a Pillow build with libraqm support")
    return ImageFont.truetype(str(path),size=size)

# Keep common Japanese punctuation and combining marks attached at soft wraps.
# Explicit newlines remain editorial decisions. This is a subset of JIS X 4051.
NO_START=set("、。，．！？）」』】〕］｝〉》ぁぃぅぇぉっゃゅょァィゥェォッャュョー…‥・々ゝゞヽヾ：；‼⁉?!,.%％)]}")
NO_END=set("（「『【〔［｛〈《([{")

def _break_units(paragraph):
    """Yield indivisible runs, even when several prohibitions coincide."""
    start = 0
    for i, char in enumerate(paragraph):
        if (i and paragraph[i - 1] not in NO_END and char not in NO_START
                and not unicodedata.category(char).startswith("M")):
            yield paragraph[start:i]
            start = i
    if paragraph:
        yield paragraph[start:]

def _layout(text, font, vertical, w, h):
    direction="ttb" if vertical else "ltr"
    def bounds(s):
        if not s:
            return (0, 0, font.size, font.size)
        return font.getbbox(s, direction=direction, language="ja")
    def length(s):
        b=bounds(s)
        return b[3]-b[1] if vertical else b[2]-b[0]
    limit=h if vertical else w
    lines=[]
    for para in text.split("\n"):
        current=""
        for unit in _break_units(para):
            if current and length(current + unit) > limit:
                lines.append(current)
                current = ""
            # Oversized units stay whole. inspect_overlay will reduce the font
            # or report overflow instead of silently violating kinsoku.
            current += unit
        lines.append(current)
    boxes=[bounds(line) for line in lines]
    sizes=[(b[2]-b[0],b[3]-b[1]) for b in boxes]
    gap=max(2,round(font.size*.19))
    tw=sum(s[0] for s in sizes)+gap*(len(lines)-1) if vertical else max(s[0] for s in sizes)
    th=max(s[1] for s in sizes) if vertical else sum(s[1] for s in sizes)+gap*(len(lines)-1)
    return lines,boxes,sizes,gap,tw,th,direction

def inspect_overlay(o,pw,ph,font_path,page_width):
    x0,y0,x1,y1=rect_px(o["rect"],pw,ph)
    w,h=x1-x0,y1-y0
    vertical=o.get("direction","vertical")=="vertical"
    kind=o["kind"]
    padding=.29 if kind in ("speech","thought","shout") else .14 if kind=="caption" else .12
    iw,ih=max(0,round(w*(1-padding))),max(0,round(h*(1-padding)))
    base=max(12,round(page_width*.024))
    maximum=round(base*o.get("font_scale",1.0))
    minimum=round(base*o.get("min_font_scale",.55))
    if minimum>maximum: raise MangaError("min_font_scale must not exceed font_scale")
    fit=None
    for size in range(maximum,minimum-1,-1):
        font=_font(font_path,size,vertical)
        layout=_layout(o["text"],font,vertical,iw,ih)
        if layout[4]<=iw and layout[5]<=ih:
            fit=(font,layout);break
    if not fit: return {"fits":False,"font_size":None,"box":[x0,y0,x1,y1]}
    font,layout=fit
    return {"fits":True,"font_size":font.size,"box":[x0,y0,x1,y1],"layout":layout,"font":font}

def _shape_mask(o,pw,ph):
    x0,y0,x1,y1=rect_px(o["rect"],pw,ph)
    w,h=x1-x0,y1-y0
    x1-=1;y1-=1
    cx,cy=(x0+x1)/2,(y0+y1)/2
    mask=Image.new("L",(pw,ph),0);d=ImageDraw.Draw(mask)
    if o["kind"]=="caption":
        d.rectangle((x0,y0,x1,y1),fill=255)
    elif o["kind"]=="shout":
        points=[]
        for i in range(24):
            a=-math.pi/2+2*math.pi*i/24
            r=1 if i%2==0 else .76
            points.append((cx+math.cos(a)*w*.5*r,cy+math.sin(a)*h*.5*r))
        d.polygon(points,fill=255)
    elif o["kind"]=="thought":
        d.ellipse((x0+w*.06,y0+h*.06,x1-w*.06,y1-h*.06),fill=255)
        for i in range(12):
            a=2*math.pi*i/12
            px=cx+math.cos(a)*w*.38;py=cy+math.sin(a)*h*.38
            d.ellipse((px-w*.12,py-h*.12,px+w*.12,py+h*.12),fill=255)
    else:
        d.ellipse((x0,y0,x1,y1),fill=255)
    if "tail" in o and o["kind"] in ("speech","shout","thought"):
        tx,ty=o["tail"][0]*pw,o["tail"][1]*ph
        dx,dy=tx-cx,ty-cy
        norm=max(1,math.hypot(dx,dy))
        if o["kind"]=="thought":
            for t,r in ((.72,.045),(.88,.028)):
                px,py=cx+t*dx,cy+t*dy
                rr=max(2,min(w,h)*r)
                d.ellipse((px-rr,py-rr,px+rr,py+rr),fill=255)
        else:
            # The triangle overlaps the main fill to remove its joining stroke.
            ux,uy=dx/norm,dy/norm
            half=min(w,h)*.12
            bx,by=cx+ux*min(w,h)*.22,cy+uy*min(w,h)*.22
            d.polygon([(bx-uy*half,by+ux*half),(bx+uy*half,by-ux*half),(tx,ty)],fill=255)
    return mask

def _draw_text(layer,o,metrics):
    font=metrics["font"]
    lines,boxes,sizes,gap,tw,th,direction=metrics["layout"]
    x0,y0,x1,y1=metrics["box"]
    w,h=x1-x0,y1-y0
    local=Image.new("RGBA",(w,h))
    d=ImageDraw.Draw(local)
    stroke=max(1,round(font.size*.08)) if o["kind"]=="sfx" else 0
    if direction=="ttb":
        pos=(w+tw)/2
        for line,b,size in zip(lines,boxes,sizes):
            if line:
                x=pos-size[0]-b[0]; y=(h-size[1])/2-b[1]
                d.text((x,y),line,font=font,direction=direction,language="ja",fill="black",stroke_width=stroke,stroke_fill="white")
            pos-=size[0]+gap
    else:
        pos=(h-th)/2
        for line,b,size in zip(lines,boxes,sizes):
            if line:
                d.text(((w-size[0])/2-b[0],pos-b[1]),line,font=font,direction=direction,language="ja",fill="black",stroke_width=stroke,stroke_fill="white")
            pos+=size[1]+gap
    if o["kind"]=="sfx" and o.get("rotation",0):
        local=local.rotate(o["rotation"],resample=Image.Resampling.BICUBIC,expand=True)
        local.thumbnail((w,h),Image.Resampling.LANCZOS)
    layer.alpha_composite(local,(x0+(w-local.width)//2,y0+(h-local.height)//2))

def _draw_overlay(balloons,letters,o,font_path,page_width,stroke):
    pw,ph=balloons.size
    metrics=inspect_overlay(o,pw,ph,font_path,page_width)
    if not metrics["fits"]: raise MangaError(f"Text cannot fit: {o['id']}")
    if o["kind"]!="sfx":
        mask=_shape_mask(o,pw,ph)
        black=mask.filter(ImageFilter.MaxFilter(stroke*2+1))
        # Later balloons occlude earlier lettering, including under tails.
        letters.paste((0,0,0,0),(0,0,pw,ph),black)
        balloons.paste((0,0,0,255),(0,0,pw,ph),black)
        balloons.paste((255,255,255,255),(0,0,pw,ph),mask)
    _draw_text(letters,o,metrics)
    return metrics["font_size"]

def render(project,page_id=None,draft=False,layers=False,pdf=False,*,preview=False):
    validation=project.validate(page_id,require_assets=not draft)
    if not validation["ok"]: raise MangaError("Validation failed",validation["issues"])
    canvas=project.data["canvas"]
    cw,ch=canvas["width"],canvas["height"]
    font=find_font(project)
    folder = "preview" if preview else "output"
    out=safe_path(project.root,folder)
    out.mkdir(parents=True,exist_ok=True)
    output=[];pdf_pages=[]
    border=max(2,round(cw*.0035))
    for page in project.selected(page_id):
        art_layer=Image.new("RGBA",(cw,ch))
        frame_layer=Image.new("RGBA",(cw,ch))
        balloon_layer=Image.new("RGBA",(cw,ch))
        text_layer=Image.new("RGBA",(cw,ch))
        meta=[]
        for p in sorted(page["panels"],key=lambda p:p["order"]):
            box,mask,poly=panel_mask(p,cw,ch)
            pw,ph=mask.size
            x0,y0,_,_=box
            job=project.job(page,p)
            asset=safe_path(project.root,job["asset_path"])
            if asset.exists():
                try:
                    with Image.open(asset) as raw:
                        source=ImageOps.exif_transpose(raw).convert("RGB")
                        art=ImageOps.fit(source,(pw,ph),Image.Resampling.LANCZOS,centering=tuple(p["art"].get("focus",[.5,.5]))).convert("RGBA")
                except (OSError,ValueError) as exc:
                    raise MangaError(f"Image cannot be read: {asset}: {exc}") from exc
            elif draft:
                art=Image.new("RGBA",(pw,ph),"#ededed");d=ImageDraw.Draw(art)
                d.line([(0,0),(pw-1,ph-1)],fill="#c4c4c4",width=3)
                d.line([(pw-1,0),(0,ph-1)],fill="#c4c4c4",width=3)
                f=_font(font,max(14,round(cw*.018)),False)
                d.text((pw/2,ph*.84),f"ART {page['id']}/{p['id']} · DRAFT",font=f,fill="#777777",anchor="mm")
            else:
                raise MangaError("Missing asset: "+job["asset_path"])
            art_layer.paste(art,(x0,y0),mask)
            if p.get("border",True):
                local=Image.new("RGBA",(pw,ph))
                draw=ImageDraw.Draw(local)
                draw.line(poly+[poly[0]],fill="black",width=border*2,joint="curve")
                local.putalpha(ImageChops.multiply(local.getchannel("A"),mask))
                frame_layer.alpha_composite(local,(x0,y0))
            overlay_metrics=[]
            if p["overlays"]:
                balloons=Image.new("RGBA",(pw,ph))
                letters=Image.new("RGBA",(pw,ph))
                for o in p["overlays"]:
                    size=_draw_overlay(balloons,letters,o,font,cw,max(1,border//2))
                    overlay_metrics.append({"id":o["id"],"font_size_px":size})
                for local_layer, page_layer in ((balloons, balloon_layer), (letters, text_layer)):
                    local_layer.putalpha(ImageChops.multiply(local_layer.getchannel("A"),mask))
                    page_layer.alpha_composite(local_layer,(x0,y0))
            meta.append({"panel_id":p["id"],"artwork_status":job["status"],"overlays":overlay_metrics})
        composite=Image.new("RGBA",(cw,ch),canvas.get("paper","#ffffff"))
        page_layers = {"art":art_layer, "frames":frame_layer, "balloons":balloon_layer, "text":text_layer}
        for layer in page_layers.values():
            composite.alpha_composite(layer)
        filename=f"{page['id']}.png"; target=safe_path(project.root,f"{folder}/{filename}")
        rgb=composite.convert("RGB")
        rgb.save(target,dpi=(canvas["dpi"],canvas["dpi"]))
        if pdf: pdf_pages.append(rgb)
        record={"page_id":page["id"],"path":f"{folder}/{filename}","sha256":file_digest(target),"panels":meta}
        if layers:
            record["layers"] = []
            for suffix,layer in page_layers.items():
                path = f"{folder}/{page['id']}.{suffix}.png"
                layer.save(safe_path(project.root,path), dpi=(canvas["dpi"],canvas["dpi"]))
                record["layers"].append({"kind":suffix,"path":path})
            # Preserve the original combined overlay export for existing clients.
            Image.alpha_composite(balloon_layer,text_layer).save(
                safe_path(project.root,f"{folder}/{page['id']}.overlays.png"),dpi=(canvas["dpi"],canvas["dpi"]))
        output.append(record)
        # Release the page buffers before allocating the next print-size page.
        for layer in page_layers.values():
            layer.close()
        composite.close()
    pdf_path=None
    if pdf and pdf_pages:
        pdf_path=folder+"/"+(page_id or "book")+".pdf"
        # Pillow otherwise inserts the current wall clock into the PDF.
        pdf_pages[0].save(
            safe_path(project.root,pdf_path), "PDF", save_all=True,
            append_images=pdf_pages[1:], resolution=canvas["dpi"],
            creationDate=None, modDate=None, quality=95, subsampling=0,
        )
    result={"ok":True,"draft":draft,"font":str(font),"font_sha256":file_digest(font),"pages":output,"pdf":pdf_path,"issues":validation["issues"]}
    atomic_json(out/("render-"+(page_id or "all")+".json"),result)
    return result
