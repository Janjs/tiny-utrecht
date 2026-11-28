"""Redraw the whole map in the paper-craft style with the trained LoRA, at double size, then blend it.

The model draws from Google's 3D render (out/render_full.png), not from the pixel-art map: the render
has the real buildings, windows and trees. The Dom tower is under scaffolding in Google's mesh, so
the tower from the hand-checked pixel drawing is pasted into the render first.

1. Upscale the render 2x and cut it into overlapping 1024 px sections (512 map px each).
2. Draw each section with mflux (FLUX.2 klein + out/lora_paper_v1 adapter). Sections already drawn
   are skipped, so the script can be stopped and run again.
3. Blend the sections into out/paper2_full.png (20480 x 12288), cross-fading in the overlaps.

usage: paper_map.py [draw|blend]   (no argument: both)
       paper_map.py dom             (just the sections around the Dom, for a comparison)
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assemble import FADE, PATCHES, H, W, ramp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCALE = 2
CW, CH = W * SCALE, H * SCALE  # canvas of the drawing
TILE, STRIDE = 1024, 896
OUT = ROOT / "out/paper2_grid"
RESULT = ROOT / "out/paper2_full.png"
ADAPTER = ROOT / "out/lora_paper_v1/0001215_adapter.safetensors"
MFLUX = ROOT / "out/mflux_env/bin/mflux-generate-flux2-edit"
PROMPT = "Turn this isometric pixel-art city map into a handmade paper craft model, same layout and camera."


def starts(length: int) -> list[int]:
    n = -(-(length - TILE) // STRIDE) + 1
    return [round(i * (length - TILE) / (n - 1)) for i in range(n)]


COL_X, ROW_Y = starts(CW), starts(CH)


def source() -> Image.Image:
    """The render with the Dom tower from the pixel map, upscaled to the drawing canvas."""
    render = Image.open(ROOT / "out/render_full.png").convert("RGB")
    pixel = Image.open(ROOT / "out/map_full.png").convert("RGB")
    for _, (fx, fy), (x0, y0, x1, y1) in PATCHES:
        box = (fx + x0, fy + y0, fx + x1, fy + y1)
        feather = 8
        mask = Image.new("L", render.size, 0)
        ImageDraw.Draw(mask).rectangle((box[0] + feather, box[1] + feather, box[2] - feather, box[3] - feather), fill=255)
        render = Image.composite(pixel, render, mask.filter(ImageFilter.GaussianBlur(feather / 2)))
    return render.resize((CW, CH), Image.LANCZOS)


def covering(x0: int, y0: int, x1: int, y1: int) -> set[tuple[int, int]]:
    """Sections that overlap a box in centre-map pixels."""
    return {(r, c) for r, y in enumerate(ROW_Y) for c, x in enumerate(COL_X)
            if x < x1 * SCALE and x + TILE > x0 * SCALE and y < y1 * SCALE and y + TILE > y0 * SCALE}


def draw(only: set[tuple[int, int]] | None = None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [(r, c) for r in range(len(ROW_Y)) for c in range(len(COL_X))
            if (only is None or (r, c) in only) and not (OUT / f"g_r{r}_c{c}_paper.png").exists()]
    if any(not (OUT / f"g_r{r}_c{c}_in.png").exists() for r, c in todo):
        src = source()
        for r, y in enumerate(ROW_Y):
            for c, x in enumerate(COL_X):
                p = OUT / f"g_r{r}_c{c}_in.png"
                if not p.exists():
                    src.crop((x, y, x + TILE, y + TILE)).save(p)
        del src
    env = dict(os.environ, HF_HUB_OFFLINE="1")
    total = len(COL_X) * len(ROW_Y)
    t0 = time.time()
    for i, (r, c) in enumerate(todo, 1):
        dst = OUT / f"g_r{r}_c{c}_paper.png"
        tmp = OUT / f"g_r{r}_c{c}_tmp.png"
        cmd = [str(MFLUX), "--model", "flux2-klein-4b", "--quantize", "8", "--lora-paths", str(ADAPTER),
               "--image-paths", str(OUT / f"g_r{r}_c{c}_in.png"), "--prompt", PROMPT,
               "--width", str(TILE), "--height", str(TILE), "--steps", "4", "--seed", "42",
               "--output", str(tmp)]
        res = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if res.returncode or not tmp.exists():
            print(f"r{r} c{c} failed:\n{res.stderr[-800:]}", flush=True)
            continue
        tmp.rename(dst)
        per = (time.time() - t0) / i
        print(f"[{total - len(todo) + i}/{total}] r{r} c{c} done, {per:.0f}s each, "
              f"~{per * (len(todo) - i) / 60:.0f} min left", flush=True)


def blend() -> None:
    ncols, nrows = len(COL_X), len(ROW_Y)
    margin_x = ((TILE - (COL_X[1] - COL_X[0])) - FADE) // 2
    margin_y = ((TILE - (ROW_Y[1] - ROW_Y[0])) - FADE) // 2
    acc = np.zeros((CH, CW, 3), dtype=np.float32)
    wsum = np.zeros((CH, CW), dtype=np.float32)
    n = 0
    for r, y in enumerate(ROW_Y):
        for c, x in enumerate(COL_X):
            p = OUT / f"g_r{r}_c{c}_paper.png"
            if not p.exists():
                continue
            img = np.asarray(Image.open(p).convert("RGB").resize((TILE, TILE)), dtype=np.float32)
            w = ramp(TILE, r > 0, r < nrows - 1, margin_y)[:, None] * ramp(TILE, c > 0, c < ncols - 1, margin_x)[None, :]
            acc[y:y + TILE, x:x + TILE] += img * w[..., None]
            wsum[y:y + TILE, x:x + TILE] += w
            n += 1
    missing = wsum < 1e-6
    if missing.any():
        print(f"warning: {missing.mean():.1%} of the map has no section yet; filled from the 1x paper map")
        base = np.asarray(Image.open(ROOT / "out/paper_full.png").convert("RGB").resize((CW, CH), Image.LANCZOS), dtype=np.float32)
        acc[missing] = base[missing]
        wsum[missing] = 1
        del base
    out = Image.fromarray(np.clip(acc / wsum[..., None], 0, 255).astype(np.uint8))
    del acc, wsum
    out.save(RESULT)
    print(f"blended {n} sections into {RESULT.relative_to(ROOT)}")


if __name__ == "__main__":
    Image.MAX_IMAGE_PIXELS = None
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step == "dom":
        draw(covering(4208, 2488, 4208 + 1024, 2488 + 1024))
    if step in ("draw", "all"):
        draw()
    if step in ("blend", "all"):
        blend()
