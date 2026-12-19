from __future__ import annotations
from .effects import ink_effects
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

def _layout(text, font, vertical, w, h, *, wrap=True):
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
            if wrap and current and length(current + unit) > limit:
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

def _annotated_units(o, vertical):
    """Validate anchored text ranges before trying any font sizes."""
    text = o["text"]
    ranges = {}
    end = 0
    for annotation in sorted(o.get("annotations", []), key=lambda a: a["start"]):
        start, base = annotation["start"], annotation["base"]
        if start < end or not text.startswith(base, start):
            raise MangaError(f"Check overlapping or stale annotation at offset {start}: {base}")
        end = start + len(base)
        if any(i < len(text) and unicodedata.category(text[i]).startswith("M") for i in (start, end)):
            raise MangaError(f"Annotation splits a combining sequence at {start}")
        if annotation["kind"] == "tcy" and not vertical:
            raise MangaError("tcy requires vertical text")
        ranges[start] = annotation

    paragraphs = [[]]
    i = 0
    while i < len(text):
        if text[i] == "\n":
            paragraphs.append([])
            i += 1
            continue
        item = ranges.get(i)
        if item is None:
            j = i + 1
            while j < len(text) and unicodedata.category(text[j]).startswith("M"):
                j += 1
            item = {"kind": "plain", "base": text[i:j]}
        groups = paragraphs[-1]
        if not groups or (text[i-1] not in NO_END and text[i] not in NO_START):
            groups.append([])
        groups[-1].append(item)
        i += len(item["base"])
    return paragraphs


def _grid_layout(paragraphs, o, font, vertical, w, h):
    """Lay out in reading and cross axes. Store placements for the drawing pass."""
    em = font.size
    ruby_em = max(1, round(em / 2))
    tracking = round(em * o.get("letter_spacing", 0))
    leading = round(em * o.get("line_spacing", .19))
    limit = h if vertical else w
    rows = []
    for paragraph in paragraphs:
        row = []
        used = 0
        for group in paragraph:
            run = []
            for item in group:
                count = 1 if item["kind"] == "tcy" else len(_cells(item["base"]))
                span = count * em + (count - 1) * tracking
                span = max(span, len(_cells(item.get("reading", ""))) * ruby_em)
                run.append((item, span))
            length = sum(span for _, span in run) + (len(run) - 1) * tracking
            if o.get("wrap", True) and row and used + tracking + length > limit:
                rows.append((row, used))
                row, used = [], 0
            used += length + (tracking if row else 0)
            row.extend(run)
        rows.append((row, used))

    along = max(length for _, length in rows)
    across = 0
    placements = []
    for row, length in rows:
        extra = ruby_em + 1 if any("reading" in a for a, _ in row) else 0
        offset = (along - length) // 2
        for item, span in row:
            placements.append((item, offset, across, extra, span))
            offset += span + tracking
        across += em + extra + leading
    across -= leading
    return {"size": (across, along) if vertical else (along, across),
            "placements": placements, "tracking": tracking, "ruby_em": ruby_em}


def _cells(text):
    cells = []
    for c in text:
        if cells and unicodedata.category(c).startswith("M"):
            cells[-1] += c
        else:
            cells.append(c)
    return cells


def _draw_grid(local, metrics, vertical, stroke):
    plan, font = metrics["grid"], metrics["font"]
    ruby_font = font.font_variant(size=plan["ruby_em"])
    width, height = plan["size"]
    left = (local.width - width) // 2
    top = (local.height - height) // 2

    def draw_run(chars, face, pos, cross, span, spacing, sideways=False):
        em = face.size
        pos += (span - len(chars) * em - (len(chars) - 1) * spacing) // 2
        direction = "ttb" if vertical and not sideways else "ltr"
        for char in chars:
            x, y = (width - cross - em, pos) if vertical else (pos, cross)
            options = dict(direction=direction, language="ja")
            x0, y0, x1, y1 = face.getbbox(char, **options)
            # Preserve punctuation placement within the Japanese em square.
            if direction == "ttb":
                # Vertical punctuation carries an offset relative to the column.
                x0, x1 = min(x0, 0), max(x1, em) if char in "、。，．" else x1
            elif not sideways:
                ascent = face.getmetrics()[0]
                y0, y1 = min(y0, ascent - round(.88 * em)), max(y1, ascent + round(.12 * em))
            pad = min(stroke, max(0, em // 4))
            tile = Image.new("RGBA", (max(1, x1-x0+2*pad), max(1, y1-y0+2*pad)))
            ImageDraw.Draw(tile).text((pad-x0, pad-y0), char, font=face, **options,
                                      fill="black", stroke_width=pad, stroke_fill="white")
            if sideways and tile.width > em:
                tile = tile.resize((em, tile.height), Image.Resampling.LANCZOS)
            tile.thumbnail((em, em), Image.Resampling.LANCZOS)
            local.alpha_composite(tile, (left+x+(em-tile.width)//2, top+y+(em-tile.height)//2))
            pos += em + spacing

    for item, pos, cross, extra, span in plan["placements"]:
        tcy = item["kind"] == "tcy"
        chars = [item["base"]] if tcy else _cells(item["base"])
        draw_run(chars, font, pos, cross + extra, span, plan["tracking"], tcy)
        if "reading" in item:
            draw_run(_cells(item["reading"]), ruby_font, pos, cross, span, 0)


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
    grid = any(k in o for k in ('annotations', 'letter_spacing', 'line_spacing'))
    paragraphs = _annotated_units(o, vertical) if grid else None
    fit=None
    for size in range(maximum,minimum-1,-1):
        font=_font(font_path,size,vertical)
        if grid:
            plan = _grid_layout(paragraphs, o, font, vertical, iw, ih)
            if plan["size"][0] <= iw and plan["size"][1] <= ih:
                return {"fits": True, "font_size": size, "box": [x0,y0,x1,y1],
                        "grid": plan, "font": font}
            continue
        layout=_layout(o["text"],font,vertical,iw,ih,wrap=o.get("wrap", True))
        if layout[4]<=iw and layout[5]<=ih:
            fit=(font,layout);break
    if not fit: return {"fits":False,"font_size":None,"box":[x0,y0,x1,y1]}
    font,layout=fit
    return {"fits":True,"font_size":font.size,"box":[x0,y0,x1,y1],"layout":layout,"font":font}

def _curved_tail(mask, cx, cy, tx, ty, short_side, bend):
    """Join a tapered quadratic ribbon to the actual oval or soft contour."""
    dx, dy = tx - cx, ty - cy
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length
    # Both supported bodies are convex. Follow the ray from the centre to
    # the last filled pixel, so a tall balloon bends only its exposed tail.
    inside, outside = 0., length
    while outside - inside > .5:
        mid = (inside + outside) / 2
        x = min(mask.width - 1, round(cx + ux * mid))
        y = min(mask.height - 1, round(cy + uy * mid))
        if mask.getpixel((x, y)):
            inside = mid
        else:
            outside = mid

    exposed = length - inside
    if exposed < 1:
        return
    half = min(short_side * .105, exposed * .34)
    span = exposed + min(inside, half * .6)
    points = []
    # Sample both edges in opposite directions. Their offset vanishes at
    # the specified tip, and they share the same centreline at every step.
    for side, steps in ((1, range(65)), (-1, range(63, -1, -1))):
        for i in steps:
            t = i / 64
            back = (1 - t) * span
            lateral = (1 - t) * (2 * bend * exposed * t + side * half * (1 - .4*t))
            points.append((round(tx - back*ux - lateral*uy),
                           round(ty - back*uy + lateral*ux)))
    ImageDraw.Draw(mask).polygon(points, fill=255)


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
    elif o.get("contour") == "soft":
        # Slightly fuller shoulders and a tapered base, with no random jitter.
        points = []
        for i in range(128):
            a = math.tau * i / 128
            u, v = math.cos(a), math.sin(a)
            x = math.copysign(abs(u) ** .8, u) * (.96 - .04*v)
            y = math.copysign(abs(v) ** .8, v)
            points.append((round(cx + x*(w-1)/2), round(cy + y*(h-1)/2)))
        d.polygon(points, fill=255)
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
        elif o.get("tail_curve"):
            _curved_tail(mask, cx, cy, tx, ty, min(w,h), o["tail_curve"])
        else:
            # The triangle overlaps the main fill to remove its joining stroke.
            ux,uy=dx/norm,dy/norm
            half=min(w,h)*.12
            bx,by=cx+ux*min(w,h)*.22,cy+uy*min(w,h)*.22
            d.polygon([(bx-uy*half,by+ux*half),(bx+uy*half,by-ux*half),(tx,ty)],fill=255)
    return mask

def _draw_text(layer,o,metrics):
    font=metrics["font"]
    x0,y0,x1,y1=metrics["box"]
    w,h=x1-x0,y1-y0
    local=Image.new("RGBA",(w,h))
    d=ImageDraw.Draw(local)
    stroke=max(1,round(font.size*.08)) if o["kind"]=="sfx" else 0
    if "grid" in metrics:
        _draw_grid(local, metrics, o.get("direction","vertical")=="vertical", stroke)
    else:
        lines,boxes,sizes,gap,tw,th,direction=metrics["layout"]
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

def covered_labels(o, pw, ph, font, page_width, zones, mask):
    """Check actual border, tail and lettering after panel clipping."""
    balloons = Image.new("RGBA", (pw, ph))
    letters = Image.new("RGBA", (pw, ph))
    stroke = max(1, round(page_width*.0035)//2)
    _draw_overlay(balloons, letters, o, font, page_width, stroke)
    coverage = ImageChops.lighter(balloons.getchannel("A"), letters.getchannel("A"))
    clipped = ImageChops.multiply(coverage, mask)
    return [label for label, box in zones if clipped.crop(box).getbbox()]


def render(project,page_id=None,draft=False,layers=False,pdf=False,*,preview=False,_destination=None,
           _candidate=None):
    if _candidate is not None and (not draft or not _destination or page_id != _candidate["page_id"]):
        raise MangaError("Candidate rendering requires an isolated page draft")
    validation=project.validate(page_id,require_assets=not draft,_candidate=_candidate)
    if not validation["ok"]: raise MangaError("Validation failed",validation["issues"])
    canvas=project.data["canvas"]
    cw,ch=canvas["width"],canvas["height"]
    font=find_font(project)
    folder = _destination or ("preview" if preview else "output")
    out=safe_path(project.root,folder)
    out.mkdir(parents=True,exist_ok=True)
    output=[];pdf_pages=[]
    border=max(2,round(cw*.0035))
    for page in project.selected(page_id):
        art_layer=Image.new("RGBA",(cw,ch))
        effects_layer = None
        frame_layer=Image.new("RGBA",(cw,ch))
        balloon_layer=Image.new("RGBA",(cw,ch))
        text_layer=Image.new("RGBA",(cw,ch))
        meta=[]
        for p in sorted(page["panels"],key=lambda p:p["order"]):
            box,mask,poly=panel_mask(p,cw,ch)
            pw,ph=mask.size
            x0,y0,_,_=box
            job=project._proof_job(page,p,_candidate)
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
            if p.get("effects"):
                if effects_layer is None:
                    effects_layer = Image.new("RGBA", (cw, ch))
                effects_layer.alpha_composite(ink_effects(mask, p["effects"]), (x0, y0))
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
        page_layers = {"art": art_layer}
        if effects_layer is not None:
            page_layers["effects"] = effects_layer
        page_layers.update(frames=frame_layer, balloons=balloon_layer, text=text_layer)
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
        pdf_path=folder+"/"+("book.page" if page_id == "book" else page_id or "book")+".pdf"
        # Pillow otherwise inserts the current wall clock into the PDF.
        pdf_pages[0].save(
            safe_path(project.root,pdf_path), "PDF", save_all=True,
            append_images=pdf_pages[1:], resolution=canvas["dpi"],
            creationDate=None, modDate=None, quality=95, subsampling=0,
        )
    result={"ok":True,"draft":draft,"font":str(font),"font_sha256":file_digest(font),"pages":output,"pdf":pdf_path,"issues":validation["issues"]}
    manifest = "all.page" if page_id == "all" else page_id or "all"
    if _destination is None:
        atomic_json(out/("render-"+manifest+".json"),result)
    return result
