"""Read-only editorial inspection. Ink and edges describe artwork, never its quality."""
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageStat

from .core import MangaError, file_digest, panel_mask, rect_px, safe_path
from .render import render


def _density(project, panel, job):
    if job["status"] != "ready":
        return None
    canvas = project.data["canvas"]
    x, y, right, bottom = rect_px(panel["rect"], canvas["width"], canvas["height"])
    w, h = right - x, bottom - y
    if min(w, h) < 40:
        raise MangaError("Panel is too small. Run validate before measuring artwork.")
    scale = 256 / max(w, h)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    with Image.open(safe_path(project.root, job["asset_path"])) as source:
        art = ImageOps.fit(ImageOps.exif_transpose(source).convert("L"), size,
                           Image.Resampling.LANCZOS, centering=tuple(panel["art"].get("focus", [.5, .5])))
    local = {**panel, "rect": [0, 0, 1, 1]}
    _, mask, _ = panel_mask(local, *size)
    if not mask.getbbox():
        return None
    ink = 1 - ImageStat.Stat(art, mask).mean[0] / 255
    # Omit the outline and the filter's own unprocessed image boundary.
    interior = mask.filter(ImageFilter.MinFilter(3))
    ImageDraw.Draw(interior).rectangle((0, 0, size[0]-1, size[1]-1), outline=0)
    edges = None
    if interior.getbbox():
        edge_map = art.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v >= 64 else 0)
        edges = round(ImageStat.Stat(edge_map, interior).mean[0] / 255, 4)
    return {"ink": round(ink, 4), "edges": edges}


def _sheet(project, pages):
    """Compose current draft thumbnails in project order, without touching proofs."""
    cols = min(4, len(pages))
    rows = math.ceil(len(pages) / cols)
    w, h = min(320, 5800 // rows), min(450, 8200 // rows)
    if w < 64:
        raise MangaError("Too many pages for one readable sheet. Select a page with page_id.")
    sheet = Image.new("RGB", (cols * (w+16), rows * (h+36)), "#333333")
    pen = ImageDraw.Draw(sheet)
    folder = safe_path(project.root, "preview")
    folder.mkdir(exist_ok=True)
    for index, page in enumerate(pages):
        # Discard each full-resolution intermediate immediately after resampling.
        with TemporaryDirectory(dir=folder) as staging:
            rel = Path(staging).relative_to(project.root).as_posix()
            rendered = render(project, page["id"], draft=True, _destination=rel)["pages"][0]
            x = (cols - 1 - index % cols) * (w+16) + 8
            y = (index // cols) * (h+36) + 6
            with Image.open(safe_path(project.root, rendered["path"])) as im:
                im.thumbnail((w, h), Image.Resampling.LANCZOS)
                sheet.paste(im, (x + (w - im.width)//2, y + 22))
            label = page["id"] if all(p["artwork_status"] == "ready" for p in rendered["panels"]) else page["id"] + " *"
            pen.text((x, y), label, fill="white")
    with TemporaryDirectory(dir=folder) as staging:
        tmp = Path(staging) / "sheet.png"
        sheet.save(tmp)
        name = "flow-" + file_digest(tmp)[:20] + ".png"
        tmp.replace(folder / name)
    return "preview/" + name


def editorial_flow(project, page_id=None, panel_id=None, sheet=False):
    """Return panels in reading order. A panel focus includes adjacent beats across page turns."""
    if panel_id is not None and page_id is None:
        raise MangaError("Supply page_id with panel_id. Use status to find a panel.")
    pages = project.selected(page_id)
    sequence = []
    for page in project.selected():
        ordered = sorted(page["panels"], key=lambda p: p["order"])
        for field in ("id", "order"):
            if len({p[field] for p in ordered}) != len(ordered):
                raise MangaError(f"Duplicate panel {field} in {page['id']}. Run validate.")
        sequence.extend((page, p) for p in ordered)
    if panel_id is not None:
        index = next((i for i, (page, p) in enumerate(sequence)
                      if page["id"] == page_id and p["id"] == panel_id), None)
        if index is None:
            raise MangaError(f"Unknown panel {page_id}/{panel_id}. Use status to find a panel.")
        sequence = sequence[max(index - 1, 0):index + 2]
        pages = [project.pages[pid] for pid in dict.fromkeys(page["id"] for page, _ in sequence)]
    elif page_id is not None:
        sequence = [(page, p) for page, p in sequence if page["id"] == page_id]

    report = []
    for page in pages:
        report.append({"page_id": page["id"], "panels": [], "silent": 0, "dialogue_chars": 0})
    by_page = {entry["page_id"]: entry for entry in report}
    for page, panel in sequence:
        job = project.job(page, panel)
        dialogue = [o for o in panel["overlays"] if o["kind"] in ("speech", "shout", "thought")]
        chars = sum(len("".join(o["text"].split())) for o in dialogue)
        entry = by_page[page["id"]]
        entry["silent"] += not panel["overlays"]
        entry["dialogue_chars"] += chars
        item = {"panel_id": panel["id"], "order": panel["order"], "shot": panel["art"]["shot"],
                "cast": panel["art"]["characters"], "overlays": [o["kind"] for o in panel["overlays"]],
                "dialogue_chars": chars, "status": job["status"], "density": _density(project, panel, job)}
        if "direction" in panel:
            item["direction"] = panel["direction"]
        if panel_id is not None:
            item["focus"] = page["id"] == page_id and panel["id"] == panel_id
            item["lines"] = [{"speaker": o.get("speaker"), "text": o["text"]} for o in dialogue]
        entry["panels"].append(item)
    result = {"panel_count": len(sequence), "pages": report}
    if sheet:
        result["sheet"] = _sheet(project, pages)
    return result
