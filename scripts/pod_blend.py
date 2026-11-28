"""Blend the drawn sections into the whole-city map and cut it into a Deep Zoom pyramid, on the GPU server.

Works one band of 1024 px tile rows at a time, so the 98,304 x 69,632 px map never has to be in memory
at once. Sections cross-fade in their overlaps (as assemble.py does). Outside Utrecht's border the map
is plain card, and the city casts a soft shadow on it, like a cut-out laid on a table.

Expects the style's sections (pod_draw.py), its sections file and /root/border.json (the border ring
in render pixels, from scripts/city.py). Writes /root/<out>/{level}/{col}_{row}.webp.
The storybook style is drawn at map scale and snapped to its poster-paint palette, which also
settles the overlaps on one line instead of two faint ones.

usage: python pod_blend.py [paper|storybook]
"""

import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path("/root")
STYLE = sys.argv[1] if len(sys.argv) > 1 else "paper"
# style -> (drawing pixels per render pixel, sections file, sections dir, output dir, palette or None)
STYLES = {
    "paper": (2, "city_sections.json", "sections", "map_files", None),
    "storybook": (1, "city_tiles.json", "sections_storybook", "storybook_files",
                  [(20, 20, 20), (255, 255, 255), (226, 35, 26), (255, 203, 5), (0, 114, 188),
                   (0, 146, 74), (156, 91, 46), (201, 201, 196), (120, 124, 130)]),
}
SCALE, SECTIONS, SECTION_DIR, OUT_DIR, PALETTE = STYLES[STYLE]
W, H = 49152, 34816                     # render canvas
CW, CH = W * SCALE, H * SCALE           # map canvas
SEC, STRIDE, FADE = 1024, 896, 64       # sections in map pixels
TILE = 1024
CARD = np.array([233, 227, 214], np.float32)  # the table the city lies on
SHADOW_OFFSET, SHADOW_BLUR, SHADOW_DARK = (14, 22), 28, 0.28
EDGE_SOFT = 1.5


def ramp(n: int, fade_start: bool, fade_end: bool, margin: int) -> np.ndarray:
    i = np.arange(n, dtype=np.float32) + 0.5
    w = np.ones(n, dtype=np.float32)
    if fade_start:
        w = np.minimum(w, np.clip((i - margin) / FADE, 0, 1))
    if fade_end:
        w = np.minimum(w, np.clip((n - i - margin) / FADE, 0, 1))
    return w


def snap(img: np.ndarray) -> np.ndarray:
    """Each pixel to the nearest palette colour."""
    pal = np.array(PALETTE, np.float32)
    out = np.empty_like(img)
    for i in range(0, img.shape[0], 128):  # in strips, to keep the distance table small
        part = img[i:i + 128]
        d = ((part[..., None, :] - pal) ** 2).sum(-1)
        out[i:i + 128] = pal[d.argmin(-1)]
    return out


def main() -> None:
    sections = [tuple(s) for s in json.loads((ROOT / SECTIONS).read_text())]
    ring = [(x * SCALE, y * SCALE) for x, y in json.loads((ROOT / "border.json").read_text())]
    have = {(r, c): (x * SCALE, y * SCALE) for r, c, x, y in sections if (ROOT / f"{SECTION_DIR}/s_r{r}_c{c}.webp").exists()}
    rows = {r for r, _ in have}
    cols = {c for _, c in have}
    nrows, ncols = max(r for r, _, _, _ in sections) + 1, max(c for _, c, _, _ in sections) + 1
    margin = ((SEC - STRIDE) - FADE) // 2
    print(f"{len(have)}/{len(sections)} sections drawn", flush=True)

    top = math.ceil(math.log2(max(CW, CH)))
    out = ROOT / OUT_DIR
    shutil.rmtree(out, ignore_errors=True)
    (out / str(top)).mkdir(parents=True)
    pad = SHADOW_BLUR * 3 + max(SHADOW_OFFSET)

    for ty in range(math.ceil(CH / TILE)):
        y0, y1 = ty * TILE, min((ty + 1) * TILE, CH)
        bh = y1 - y0
        acc = np.zeros((bh, CW, 3), np.float32)
        wsum = np.zeros((bh, CW), np.float32)
        for (r, c), (sx, sy) in have.items():
            if sy >= y1 or sy + SEC <= y0:
                continue
            img = np.asarray(Image.open(ROOT / f"{SECTION_DIR}/s_r{r}_c{c}.webp").convert("RGB"), np.float32)
            w = ramp(SEC, r > 0, r < nrows - 1, margin)[:, None] * ramp(SEC, c > 0, c < ncols - 1, margin)[None, :]
            a0, a1 = max(y0, sy), min(y1, sy + SEC)
            acc[a0 - y0:a1 - y0, sx:sx + SEC] += img[a0 - sy:a1 - sy] * w[a0 - sy:a1 - sy, :, None]
            wsum[a0 - y0:a1 - y0, sx:sx + SEC] += w[a0 - sy:a1 - sy]
        drawn = wsum > 1e-6
        city = np.where(drawn[..., None], acc / np.maximum(wsum, 1e-6)[..., None], CARD)
        del acc, wsum
        if PALETTE:
            city = snap(city)

        # the border mask for this band (with room for the shadow blur), and the shadow it casts
        m = Image.new("L", (CW, bh + 2 * pad), 0)
        ImageDraw.Draw(m).polygon([(x, y - y0 + pad) for x, y in ring], fill=255)
        mask = np.asarray(m.filter(ImageFilter.GaussianBlur(EDGE_SOFT)), np.float32)[pad:pad + bh] / 255
        sh = Image.new("L", (CW, bh + 2 * pad), 0)
        ImageDraw.Draw(sh).polygon([(x + SHADOW_OFFSET[0], y - y0 + pad + SHADOW_OFFSET[1]) for x, y in ring], fill=255)
        shadow = np.asarray(sh.filter(ImageFilter.GaussianBlur(SHADOW_BLUR)), np.float32)[pad:pad + bh] / 255
        table = CARD * (1 - SHADOW_DARK * shadow)[..., None]
        band = (city * mask[..., None] + table * (1 - mask[..., None])).clip(0, 255).astype(np.uint8)
        del city, mask, shadow, table

        im = Image.fromarray(band)
        for tx in range(math.ceil(CW / TILE)):
            im.crop((tx * TILE, 0, min((tx + 1) * TILE, CW), bh)).save(out / f"{top}/{tx}_{ty}.webp", quality=88, method=4)
        print(f"band {ty + 1}/{math.ceil(CH / TILE)}", flush=True)

    # lower levels: each tile is the four tiles above it, halved
    for level in range(top - 1, -1, -1):
        (out / str(level)).mkdir()
        s = 2 ** (top - level)
        lw, lh = math.ceil(CW / s), math.ceil(CH / s)
        for ty in range(math.ceil(lh / TILE)):
            for tx in range(math.ceil(lw / TILE)):
                tw, th = min(TILE, lw - tx * TILE), min(TILE, lh - ty * TILE)
                canvas = Image.new("RGB", (tw * 2, th * 2), tuple(CARD.astype(int)))
                for dy in (0, 1):
                    for dx in (0, 1):
                        p = out / f"{level + 1}/{tx * 2 + dx}_{ty * 2 + dy}.webp"
                        if p.exists():
                            canvas.paste(Image.open(p), (dx * TILE, dy * TILE))
                canvas.resize((tw, th), Image.LANCZOS).save(out / f"{level}/{tx}_{ty}.webp", quality=88, method=4)
        print(f"level {level} done", flush=True)
    size = sum(p.stat().st_size for p in out.rglob("*.webp"))
    print(f"map_files: {size / 1e9:.2f} GB, levels 0-{top}", flush=True)


if __name__ == "__main__":
    main()
