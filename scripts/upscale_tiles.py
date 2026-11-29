"""Sharpen the top level of site/map_files/ with Real-ESRGAN, locally on the Mac GPU.

Each 1024 px tile is padded with 32 px of its neighbours (so no seams), run through
realesrgan-x4plus-anime at 4x, scaled back to its own size, and blended with the original
(ORIGINAL share) so the paper grain survives. Blank background tiles are skipped.
Originals are kept in out/map_files_17_orig/; finished tiles are skipped, so it can be stopped
and run again. Then the lower levels are rebuilt from the new top level.

Needs the macOS build of realesrgan-ncnn-vulkan unpacked in out/tools/realesrgan/
(github.com/xinntao/Real-ESRGAN releases, v0.2.5.0). Bump MAP_VERSION in site/index.html after.

usage: upscale_tiles.py [tiles|levels]   (no argument: both)
"""

import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
FILES = ROOT / "site/map_files"
ORIG = ROOT / "out/map_files_17_orig"
WORK = ROOT / "out/upscale_work"
BIN = ROOT / "out/tools/realesrgan/realesrgan-ncnn-vulkan"
MODEL = "realesrgan-x4plus-anime"
TILE, PAD, BATCH = 1024, 32, 16
ORIGINAL = 0.25  # share of the original tile kept, for the paper texture
BLANK = 1934  # file size of the empty background tile


def top_level() -> int:
    return max(int(p.name) for p in FILES.iterdir() if p.name.isdigit())


def tiles() -> None:
    top = top_level()
    if not ORIG.exists():
        shutil.copytree(FILES / str(top), ORIG)
    names = sorted(p.name for p in ORIG.glob("*.webp"))
    cols = 1 + max(int(n.split("_")[0]) for n in names)
    rows = 1 + max(int(n.split("_")[1].split(".")[0]) for n in names)
    done = WORK / "done"
    done.mkdir(parents=True, exist_ok=True)
    todo = [n for n in names if (ORIG / n).stat().st_size != BLANK and not (done / n).exists()]
    print(f"{len(todo)} tiles to do", flush=True)

    def orig(c: int, r: int) -> Image.Image | None:
        p = ORIG / f"{c}_{r}.webp"
        return Image.open(p).convert("RGB") if 0 <= c < cols and 0 <= r < rows else None

    t0 = time.time()
    for b in range(0, len(todo), BATCH):
        batch = todo[b:b + BATCH]
        src, out = WORK / "in", WORK / "out"
        shutil.rmtree(src, ignore_errors=True); shutil.rmtree(out, ignore_errors=True)
        src.mkdir(); out.mkdir()
        for n in batch:
            c, r = int(n.split("_")[0]), int(n.split("_")[1].split(".")[0])
            canvas = Image.new("RGB", (TILE + 2 * PAD,) * 2)
            for dc in (-1, 0, 1):
                for dr in (-1, 0, 1):
                    im = orig(c + dc, r + dr)
                    if im is None:  # mirror the tile itself at the canvas edge
                        im = orig(c, r)
                    canvas.paste(im, (PAD + dc * TILE, PAD + dr * TILE))
            canvas.save(src / n.replace(".webp", ".png"))
        res = subprocess.run([str(BIN), "-i", str(src), "-o", str(out), "-n", MODEL, "-s", "4", "-f", "png"],
                             cwd=BIN.parent, capture_output=True, text=True)
        if res.returncode:
            sys.exit(res.stderr[-800:])
        for n in batch:
            up = Image.open(out / n.replace(".webp", ".png")).convert("RGB")
            up = up.resize((TILE + 2 * PAD,) * 2, Image.LANCZOS).crop((PAD, PAD, PAD + TILE, PAD + TILE))
            img = Image.blend(up, Image.open(ORIG / n).convert("RGB"), ORIGINAL)
            img.save(FILES / str(top) / n, quality=88, method=4)
            (done / n).touch()
        k = b + len(batch)
        per = (time.time() - t0) / k
        print(f"[{k}/{len(todo)}] {per:.1f}s per tile, ~{per * (len(todo) - k) / 60:.0f} min left", flush=True)


def levels() -> None:
    """Rebuild each lower level from the four tiles above it, as scripts/pod_blend.py does."""
    top = top_level()
    for level in range(top - 1, -1, -1):
        above = FILES / str(level + 1)
        names = [p.name for p in above.glob("*.webp")]
        cols = 1 + max(int(n.split("_")[0]) for n in names)
        rows = 1 + max(int(n.split("_")[1].split(".")[0]) for n in names)
        for ty in range((rows + 1) // 2):
            for tx in range((cols + 1) // 2):
                parts = [(dx, dy, above / f"{tx * 2 + dx}_{ty * 2 + dy}.webp") for dy in (0, 1) for dx in (0, 1)]
                parts = [(dx, dy, Image.open(p)) for dx, dy, p in parts if p.exists()]
                w = sum(im.width for dx, dy, im in parts if dy == 0)
                h = sum(im.height for dx, dy, im in parts if dx == 0)
                canvas = Image.new("RGB", (w, h))
                for dx, dy, im in parts:
                    canvas.paste(im, (dx * TILE, dy * TILE))
                canvas.resize((max(1, w // 2), max(1, h // 2)), Image.LANCZOS).save(
                    FILES / f"{level}/{tx}_{ty}.webp", quality=88, method=4)
        print(f"level {level} done", flush=True)


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("tiles", "all"):
        tiles()
    if step in ("levels", "all"):
        levels()
