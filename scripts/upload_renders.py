"""Send the whole-city renders to the GPU server as they are captured.

Each shot in data/city_shots.json is saved as a JPEG (quality 95, a tenth of the PNG size) with the
Dom tower patch applied, then copied to the server. Keeps going until every shot has been sent.

usage: upload_renders.py <ssh host> <ssh port>
"""

import json
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assemble import PATCHES  # noqa: E402
from city import DX, DY, SHOT  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "out/render_city"
OUT = ROOT / "out/render_city_jpg"


def patched(r: int, c: int) -> Image.Image:
    img = Image.open(SRC / f"r{r}_c{c}.png").convert("RGB")
    pixel = None
    for _, (fx, fy), (x0, y0, x1, y1) in PATCHES:
        # the patch box in this shot's pixels
        bx0, by0 = fx + x0 + DX - c * SHOT, fy + y0 + DY - r * SHOT
        bx1, by1 = fx + x1 + DX - c * SHOT, fy + y1 + DY - r * SHOT
        if bx1 <= 0 or by1 <= 0 or bx0 >= SHOT or by0 >= SHOT:
            continue
        if pixel is None:
            Image.MAX_IMAGE_PIXELS = None
            pixel = Image.open(ROOT / "out/map_full.png").convert("RGB")
        # the pixel map is in centre pixels: crop the area under this shot
        under = pixel.crop((c * SHOT - DX, r * SHOT - DY, c * SHOT - DX + SHOT, r * SHOT - DY + SHOT))
        feather = 8
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).rectangle((bx0 + feather, by0 + feather, bx1 - feather, by1 - feather), fill=255)
        img = Image.composite(under, img, mask.filter(ImageFilter.GaussianBlur(feather / 2)))
    return img


def main(host: str, port: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    shots = [tuple(s) for s in json.loads((ROOT / "data/city_shots.json").read_text())]
    subprocess.run(["ssh", "-p", port, host, "mkdir -p /root/renders"], check=True)
    sent = set()
    while len(sent) < len(shots):
        batch = []
        for r, c in shots:
            if (r, c) in sent or not (SRC / f"r{r}_c{c}.png").exists():
                continue
            dst = OUT / f"r{r}_c{c}.jpg"
            if not dst.exists():
                patched(r, c).save(dst, quality=95)
            batch.append(dst)
        if batch:
            subprocess.run(["scp", "-q", "-P", port, *map(str, batch), f"{host}:/root/renders/"], check=True)
            sent.update((int(p.stem.split("_")[0][1:]), int(p.stem.split("_c")[1])) for p in batch)
            print(f"sent {len(sent)}/{len(shots)}", flush=True)
        else:
            time.sleep(30)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
