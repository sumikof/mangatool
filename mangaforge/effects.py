"""Reproducible black ink effects in panel coordinates, below the frame."""
import math
from PIL import Image, ImageChops, ImageDraw


def ink_effects(mask, effects):
    width, height = mask.size
    layer = Image.new("RGBA", mask.size)
    for spec in effects:
        ink = Image.new("L", mask.size)
        draw = ImageDraw.Draw(ink)
        strength = round(255 * spec.get("opacity", 0.7))
        n = spec.get("count", 60)
        pitch = max(4, round(min(width, height) / n))
        if spec["kind"] == "tone":
            # Staggered halftone lattice. Use repeated tiles at print sizes.
            tile = Image.new("L", (pitch * 2, pitch * 2))
            dots = ImageDraw.Draw(tile)
            for x in (pitch // 2, pitch + pitch // 2):
                r = max(1, pitch // 5)
                dots.ellipse((x-r, x-r, x+r-1, x+r-1), fill=strength)
            strip = Image.new("L", (width, tile.height))
            for x in range(0, width, tile.width):
                strip.paste(tile, (x, 0))
            for y in range(0, height, tile.height):
                ink.paste(strip, (0, y))
        elif spec["kind"] == "speed":
            for i in range(n):
                y = round(height * (i + .5) / n)
                end = round(width * (.3 + (i * 37 % 53) / 90))
                draw.line((0, y, end, y), fill=strength, width=max(1, pitch // 9))
        else:
            cx, cy = spec.get("center", [.5, .5])
            diagonal = math.hypot(width, height)
            for i in range(n):
                angle = 2 * math.pi * i / n
                dx, dy = math.cos(angle), math.sin(angle)
                gap = min(width, height) * (.27 + (i * 17 % 23) / 100)
                x, y = cx * width + dx * diagonal, cy * height + dy * diagonal
                r = diagonal * .24 / n
                draw.polygon([(cx * width + dx * gap, cy * height + dy * gap),
                              (x - dy*r, y + dx*r), (x + dy*r, y - dx*r)], fill=strength)
        layer.putalpha(ImageChops.lighter(layer.getchannel("A"), ink))
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    return layer
