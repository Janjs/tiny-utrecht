"""Cut the hand-made drawings of one style into training pairs for an edit LoRA.

Reads out/styles/<section>_<style>.png for every section that has one, and writes 512 px
crops at map scale to out/train_<style>/, in the layout mflux-train detects as edit training:
NN_in.png (pixel-art map), NN_in.txt (prompt), NN_out.png (the styled drawing).
Crops are never mirrored or rotated: the camera and the light direction are part of the style.

A drawing that does not line up with the map is left out, since it would teach the model to
move buildings. Alignment is measured on the edges of 256 px patches.

usage: style_pairs.py <style>
"""

import shutil
import sys

import cv2
import numpy as np
from PIL import Image

from style_section import OUT, ROOT, SECTIONS, SIZE

CROP, STRIDE = 512, 256
MAX_SHIFT = 3.0  # px, the 90th percentile over patches that have a clear match
MIN_MATCH = 0.10  # phase-correlation response below this is no match (flat grass, water)

PROMPTS = {
    "paper": "Turn this isometric pixel-art city map into a handmade paper craft model, same layout and camera.",
}


def edges(img: Image.Image) -> np.ndarray:
    g = cv2.GaussianBlur(np.asarray(img.convert("L"), dtype=np.float32), (0, 0), 1.5)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


def shift(a: Image.Image, b: Image.Image) -> tuple[float, float]:
    """(90th-percentile offset in px, share of patches with a clear match)."""
    ea, eb, n = edges(a), edges(b), 256
    window = cv2.createHanningWindow((n, n), cv2.CV_32F)
    found = []
    for y in range(0, SIZE, n):
        for x in range(0, SIZE, n):
            (dx, dy), match = cv2.phaseCorrelate(ea[y:y + n, x:x + n].copy(), eb[y:y + n, x:x + n].copy(), window)
            if match >= MIN_MATCH:
                found.append(float(np.hypot(dx, dy)))
    return (float(np.percentile(found, 90)) if found else 99.0), len(found) / (SIZE // n) ** 2


def main(style: str) -> None:
    full = Image.open(ROOT / "out/map_full.png").convert("RGB")
    out = ROOT / f"out/train_{style}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    count = 0
    for section, (x, y) in SECTIONS.items():
        src = OUT / f"{section}_{style}.png"
        if not src.exists():
            continue
        layout = full.crop((x, y, x + SIZE, y + SIZE))
        drawn = Image.open(src).convert("RGB").resize((SIZE, SIZE), Image.LANCZOS)
        off, matched = shift(layout, drawn)
        ok = off <= MAX_SHIFT and matched >= 0.5
        print(f"{section:15s} shift {off:.1f} px, matched {matched:.0%}  {'ok' if ok else 'LEFT OUT'}")
        if not ok:
            continue
        for cy in range(0, SIZE - CROP + 1, STRIDE):
            for cx in range(0, SIZE - CROP + 1, STRIDE):
                box = (cx, cy, cx + CROP, cy + CROP)
                name = f"{section}_{cy}_{cx}"
                layout.crop(box).save(out / f"{name}_in.png")
                drawn.crop(box).save(out / f"{name}_out.png")
                (out / f"{name}_in.txt").write_text(PROMPTS[style])
                count += 1
    print(f"{count} pairs in {out.relative_to(ROOT)}")


if __name__ == "__main__":
    Image.MAX_IMAGE_PIXELS = None
    main(sys.argv[1])
