"""Cut the storybook teacher drawings into training pairs for the pod's FLUX.2 klein edit LoRA.

The whole-city map is drawn from Google's render shots (out/render_city_jpg, Dom tower already patched),
so the pairs are render -> drawing, both at map scale (one drawing pixel per render pixel).
Reads out/styles/<section>_storybook.png and writes out/train_storybook/train.parquet with the
columns cond (render crop), image (drawing crop) and prompt, as diffusers' img2img trainer loads it.

usage: storybook_pairs.py
"""

import io
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from city import DX, DY, SHOT  # noqa: E402
from style_pairs import MAX_SHIFT, shift  # noqa: E402
from style_section import OUT, ROOT, SECTIONS, SIZE  # noqa: E402

PROMPT = "Turn this isometric city render into a simple toddler picture book drawing, same layout and camera."
CROP, STRIDE = 512, 128
SHOTS = ROOT / "out/render_city_jpg"


def render(x: int, y: int, size: int) -> Image.Image:
    """Render pixels of a centre-canvas box, from the patched city shots."""
    x, y = x + DX, y + DY
    img = Image.new("RGB", (size, size))
    for r in range(y // SHOT, (y + size - 1) // SHOT + 1):
        for c in range(x // SHOT, (x + size - 1) // SHOT + 1):
            img.paste(Image.open(SHOTS / f"r{r}_c{c}.jpg").convert("RGB"), (c * SHOT - x, r * SHOT - y))
    return img


def png(img: Image.Image) -> dict:
    b = io.BytesIO()
    img.save(b, "PNG")
    return {"bytes": b.getvalue(), "path": None}


def main() -> None:
    Image.MAX_IMAGE_PIXELS = None
    layout_full = Image.open(ROOT / "out/map_full.png").convert("RGB")
    rows = []
    for section, (x, y) in SECTIONS.items():
        src = OUT / f"{section}_storybook.png"
        if not src.exists():
            continue
        cond = render(x, y, SIZE)
        drawn = Image.open(src).convert("RGB").resize((SIZE, SIZE), Image.LANCZOS)
        off, matched = shift(layout_full.crop((x, y, x + SIZE, y + SIZE)), drawn)
        ok = off <= MAX_SHIFT * 2 and matched >= 0.5  # a flat, simplified drawing matches less tightly
        print(f"{section:15s} shift {off:.1f} px, matched {matched:.0%}  {'ok' if ok else 'LEFT OUT'}")
        if not ok:
            continue
        for cy in range(0, SIZE - CROP + 1, STRIDE):
            for cx in range(0, SIZE - CROP + 1, STRIDE):
                box = (cx, cy, cx + CROP, cy + CROP)
                rows.append({"cond": png(cond.crop(box)), "image": png(drawn.crop(box)), "prompt": PROMPT})
    out = ROOT / "out/train_storybook"
    out.mkdir(parents=True, exist_ok=True)
    img_t = pa.struct([("bytes", pa.binary()), ("path", pa.string())])
    schema = pa.schema([("cond", img_t), ("image", img_t), ("prompt", pa.string())],
                       metadata={"huggingface": '{"info": {"features": {"cond": {"_type": "Image"}, '
                                                '"image": {"_type": "Image"}, "prompt": {"dtype": "string", "_type": "Value"}}}}'})
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), out / "train.parquet")
    print(f"{len(rows)} pairs in {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
