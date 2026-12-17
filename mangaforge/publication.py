"""Review-gated RGB proofing with lossless PDF page images."""
import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import zlib

from PIL import Image, ImageDraw

from .core import MangaError, atomic_json, digest, file_digest, safe_path, serialized_write
from .render import render
from .review import require_approved


def _sheet(page, bleed, marks):
    """Extend the outermost pixels into bleed, leaving the approved trim intact."""
    w, h = page.size
    inset = bleed + marks
    sheet = Image.new("RGB", (w + 2 * inset, h + 2 * inset), "white")
    sheet.paste(page, (inset, inset))
    right, bottom = w + inset, h + inset
    if bleed:
        for x, dest in [(0, marks), (w - 1, right)]:
            sheet.paste(page.crop((x, 0, x + 1, h)).resize((bleed, h)), (dest, inset))
        for y, dest in [(inset, marks), (bottom - 1, bottom)]:
            row = sheet.crop((marks, y, right + bleed, y + 1))
            sheet.paste(row.resize((row.width, bleed)), (marks, dest))
    if marks:
        draw = ImageDraw.Draw(sheet)
        for x in (inset, right):
            for y in (inset, bottom):
                dx = -1 if x == inset else 1
                dy = -1 if y == inset else 1
                # Keep the ink strictly outside the bleed box.
                ax, ay = x - (dx < 0), y - (dy < 0)
                draw.line((ax + dx * bleed, y, ax + dx * (inset - 1), y), fill="black")
                draw.line((x, ay + dy * bleed, x, ay + dy * (inset - 1)), fill="black")
    return sheet


def _svg(project, entry, target):
    canvas = project.data["canvas"]
    w, h = canvas["width"], canvas["height"]
    paper = canvas.get("paper", "#ffffff")
    with target.open("w", encoding="utf-8") as fp:
        fp.write(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                 f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
                 f'width="{w * 25.4 / canvas["dpi"]:.6f}mm" height="{h * 25.4 / canvas["dpi"]:.6f}mm" '
                 f'viewBox="0 0 {w} {h}"><rect width="{w}" height="{h}" fill="{paper}"/>')
        for layer in entry["layers"]:
            kind = layer["kind"]
            encoded = base64.b64encode(safe_path(project.root, layer["path"]).read_bytes()).decode("ascii")
            fp.write(f'<g id="{kind}" inkscape:groupmode="layer" inkscape:label="{kind}">'
                     f'<image width="{w}" height="{h}" xlink:href="data:image/png;base64,{encoded}"/></g>')
        fp.write("</svg>")


def _pdf(fp, paths, dpi, bleed, marks):
    """Write a minimal PDF 1.4 with three objects per page and a classic xref."""
    offsets = []

    def obj(fields, stream=None):
        offsets.append(fp.tell())
        fp.write(f"{len(offsets)} 0 obj\n<< {fields}".encode())
        if stream is None:
            fp.write(b" >>")
        else:
            fp.write(f" /Length {len(stream)} >>\nstream\n".encode())
            fp.write(stream)
            fp.write(b"\nendstream")
        fp.write(b"\nendobj\n")

    fp.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    obj("/Type /Catalog /Pages 2 0 R /ViewerPreferences << /Direction /R2L >>")
    children = " ".join(f"{3 + i * 3} 0 R" for i in range(len(paths)))
    obj(f"/Type /Pages /Count {len(paths)} /Kids [{children}]")
    scale = 72 / dpi
    for path in paths:
        with Image.open(path) as sheet:
            w, h = sheet.size

            def box(margin):
                coords = (margin, margin, w - margin, h - margin)
                return "[" + " ".join(f"{v * scale:.6f}" for v in coords) + "]"

            page = len(offsets) + 1
            obj(f"/Type /Page /Parent 2 0 R /MediaBox {box(0)} /TrimBox {box(bleed + marks)} "
                f"/BleedBox {box(marks)} /Resources << /XObject << /Im {page + 1} 0 R >> >> "
                f"/Contents {page + 2} 0 R")
            obj(f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
                "/BitsPerComponent 8 /Filter /FlateDecode", zlib.compress(sheet.tobytes()))
            obj("", f"q {w * scale:.6f} 0 0 {h * scale:.6f} 0 0 cm /Im Do Q".encode())
    start = fp.tell()
    count = len(offsets) + 1
    fp.write(f"xref\n0 {count}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        fp.write(f"{offset:010d} 00000 n \n".encode())
    fp.write(f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())


@serialized_write
def publish(project, bleed_mm=3, marks_mm=5):
    """Export only after all pages pass source-aware review and strict validation."""
    for value in (bleed_mm, marks_mm):
        if type(value) not in (float, int) or not 0 <= value <= 20:
            raise MangaError("bleed_mm and marks_mm must be numbers between 0 and 20")
    require_approved(project)
    directory = safe_path(project.root, "output/print")
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as staging:
        bundle = Path(staging) / "bundle"
        result = _build(project, bundle, bleed_mm, marks_mm)
        # Address every file by content, never replace a previous edition in place.
        files = {p.relative_to(bundle).as_posix(): file_digest(p)
                 for p in bundle.rglob("*") if p.is_file()}
        edition = digest(files)
        target = directory / edition
        prefix = f"output/print/{edition}/"
        for entry in result["pages"]:
            for item in [entry, *entry["layers"]]:
                item["path"] = prefix + "pages/" + Path(item["path"]).name
            for key in ("svg", "sheet"):
                entry[key] = prefix + entry[key]
        result["spreads"] = [prefix + name for name in result["spreads"]]
        result.update(pdf=prefix + "book.pdf", edition=edition)
        if target.exists():
            if target.is_symlink() or any(
                file_digest(safe_path(target, name)) != expected for name, expected in files.items()
            ):
                raise MangaError("Published files changed. Inspect the existing edition before retrying.")
        else:
            bundle.rename(target)
        atomic_json(directory / "manifest.json", result)
        return result


def _build(project, directory, bleed_mm, marks_mm):
    destination = (directory / "pages").relative_to(project.root).as_posix()
    result = render(project, layers=True, _destination=destination)
    upscale = [issue for issue in result["issues"] if issue["code"] == "ASSET_UPSCALE"]
    if upscale:
        raise MangaError("Supply full-resolution artwork before printing.", upscale)
    canvas = project.data["canvas"]
    dpi = canvas["dpi"]
    bleed, marks = [round(mm * dpi / 25.4) for mm in (bleed_mm, marks_mm)]

    def path(name):
        return safe_path(directory, name)

    pages = result["pages"]
    sheets, spreads = [], []
    for index, entry in enumerate(pages):
        pid = entry["page_id"]
        svg = f"{pid}.svg"
        png = f"{pid}.sheet.png"
        _svg(project, entry, path(svg))
        with Image.open(safe_path(project.root, entry["path"])) as page:
            sheet = _sheet(page, bleed, marks)
            sheet.save(path(png), dpi=(dpi, dpi))
            sheet.close()
            sheets.append(path(png))
            entry.update(svg=svg, sheet=png)
            if index % 2 == 0:
                spread = Image.new("RGB", (2 * page.width, page.height), canvas.get("paper", "#ffffff"))
                spread.paste(page, (page.width, 0))
            else:
                spread.paste(page, (0, 0))
            if index % 2 or index == len(pages) - 1:
                name = f"spread-{len(spreads) + 1:03d}.png"
                spread.save(path(name), dpi=(dpi, dpi))
                spread.close()
                spreads.append(name)
    with path("book.pdf").open("wb") as fp:
        _pdf(fp, sheets, dpi, bleed, marks)
    result.update(spreads=spreads, bleed_px=bleed, marks_px=marks, dpi=dpi)
    return result
