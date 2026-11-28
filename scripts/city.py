"""The whole-municipality canvas: its size, Utrecht's border on it, and which shots and tiles it needs.

The city canvas is the centre canvas widened by whole 2048 px shots, so centre pixel (x, y) is city
pixel (x + DX, y + DY). The border comes from OSM (data/osm_municipality.json), projected with the
render camera by render/border.mjs into data/border_px.json, in centre-canvas pixels.

usage: city.py   -> data/city_shots.json (render list, centre first) and a summary
"""

import json
import sys
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from water import _join  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
VIEW = json.loads((ROOT / "render/view.json").read_text())
SHOT = VIEW["shot_px"]
W, H = VIEW["city"]["canvas_px"]
DX = VIEW["origin_px"][0] - VIEW["city"]["origin_px"][0]
DY = VIEW["origin_px"][1] - VIEW["city"]["origin_px"][1]
TILE, STRIDE = 1024, 896
MASK_SCALE = 16  # border mask is kept at 1/16 size


def border_rings() -> list[list[tuple[float, float]]]:
    parts = json.loads((ROOT / "data/border_px.json").read_text())
    return [[(x + DX, y + DY) for x, y in ring] for ring in _join(parts)]


@cache
def border_mask() -> np.ndarray:
    """True inside the municipality, at 1/MASK_SCALE of the canvas."""
    m = Image.new("L", (W // MASK_SCALE, H // MASK_SCALE), 0)
    d = ImageDraw.Draw(m)
    for ring in border_rings():
        d.polygon([(x / MASK_SCALE, y / MASK_SCALE) for x, y in ring], fill=255)
    return np.asarray(m) > 0


def touches(x: int, y: int, size: int, pad: int) -> bool:
    m, s = border_mask(), MASK_SCALE
    return bool(m[max(0, (y - pad) // s):(y + size + pad) // s, max(0, (x - pad) // s):(x + size + pad) // s].any())


def starts(length: int) -> list[int]:
    n = -(-(length - TILE) // STRIDE) + 1
    return [round(i * (length - TILE) / (n - 1)) for i in range(n)]


COL_X, ROW_Y = starts(W), starts(H)


def centre_first(cells, cx: float, cy: float):
    return sorted(cells, key=lambda rc: (rc[2] - cx) ** 2 + (rc[3] - cy) ** 2)


def shots() -> list[tuple[int, int]]:
    cells = [(r, c, c * SHOT, r * SHOT) for r in range(H // SHOT) for c in range(W // SHOT)
             if touches(c * SHOT, r * SHOT, SHOT, 256)]
    return [(r, c) for r, c, _, _ in centre_first(cells, DX + 5120, DY + 3072)]


def tiles() -> list[tuple[int, int, int, int]]:
    """(row, col, x, y) of every grid tile that reaches into the city, centre first."""
    cells = [(r, c, x, y) for r, y in enumerate(ROW_Y) for c, x in enumerate(COL_X) if touches(x, y, TILE, 128)]
    return centre_first(cells, DX + 5120, DY + 3072)


# the paper map is drawn at double size: a 1024 px section covers 512 x 512 render pixels
SCALE = 2
SEC = TILE // SCALE
SEC_STRIDE = STRIDE // SCALE
SEC_X = [x for x in range(0, W - SEC + 1, SEC_STRIDE)]
SEC_Y = [y for y in range(0, H - SEC + 1, SEC_STRIDE)]


def sections() -> list[tuple[int, int, int, int]]:
    """(row, col, x, y) in render pixels of every double-size section that reaches into the city, centre first."""
    cells = [(r, c, x, y) for r, y in enumerate(SEC_Y) for c, x in enumerate(SEC_X) if touches(x, y, SEC, 64)]
    return centre_first(cells, DX + 5120, DY + 3072)


def shots_for_sections() -> list[tuple[int, int]]:
    """Every shot that any section needs pixels from."""
    need = set()
    for _, _, x, y in sections():
        for sy in range(y // SHOT, (y + SEC - 1) // SHOT + 1):
            for sx in range(x // SHOT, (x + SEC - 1) // SHOT + 1):
                need.add((sy, sx))
    return [(r, c) for r, c, _, _ in centre_first([(r, c, c * SHOT, r * SHOT) for r, c in need], DX + 5120, DY + 3072)]


if __name__ == "__main__":
    s = shots_for_sections()
    (ROOT / "data/city_shots.json").write_text(json.dumps(s))
    secs = sections()
    (ROOT / "data/city_sections.json").write_text(json.dumps(secs))
    print(f"canvas {W}x{H}, centre offset ({DX}, {DY}), {len(s)} shots, {len(secs)} double-size sections")
