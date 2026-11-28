"""Draw the whole-city paper map on a GPU server (diffusers + CUDA), section by section.

Runs on the server, not the Mac. Expects:
  /root/renders/r{row}_c{col}.jpg       Google render shots (scripts/upload_renders.py)
  /root/<sections file>                 (row, col, x, y) of each section in render pixels (scripts/city.py)
  the style's LoRA (see STYLES)
Writes /root/<out dir>/s_r{row}_c{col}.webp (1024 px). Sections already drawn are skipped,
and sections whose shots haven't arrived yet are retried, so it can run while renders are uploading.

usage: python pod_draw.py [paper|storybook]
"""

import json
import sys
import time
from pathlib import Path

import torch
from diffusers import Flux2KleinPipeline
from PIL import Image

# style -> (prompt, drawing pixels per render pixel, sections file, LoRA, output dir)
STYLES = {
    "paper": ("Turn this isometric pixel-art city map into a handmade paper craft model, same layout and camera.",
              2, "city_sections.json", "paper_lora_diffusers.safetensors", "sections"),
    # simple enough to draw at map scale: a quarter of the sections
    "storybook": ("Turn this isometric city render into a simple toddler picture book drawing, same layout and camera.",
                  1, "city_tiles.json", "lora_storybook/pytorch_lora_weights.safetensors", "sections_storybook"),
}
STYLE = sys.argv[1] if len(sys.argv) > 1 else "paper"
PROMPT, SCALE, SECTIONS, LORA, OUT_DIR = STYLES[STYLE]
SHOT = 2048
SEC = 1024 // SCALE
ROOT = Path("/root")
RENDERS, OUT = ROOT / "renders", ROOT / OUT_DIR


def main() -> None:
    OUT.mkdir(exist_ok=True)
    sections = [tuple(s) for s in json.loads((ROOT / SECTIONS).read_text())]
    pipe = Flux2KleinPipeline.from_pretrained("black-forest-labs/FLUX.2-klein-4B", torch_dtype=torch.bfloat16).to("cuda")
    pipe.load_lora_weights(str(ROOT / LORA), adapter_name=STYLE)
    pipe.set_progress_bar_config(disable=True)
    shots: dict[tuple[int, int], Image.Image] = {}

    def shot(r: int, c: int) -> Image.Image | None:
        if (r, c) not in shots:
            p = RENDERS / f"r{r}_c{c}.jpg"
            if not p.exists():
                return None
            try:
                shots[(r, c)] = Image.open(p).convert("RGB")
            except OSError:  # still being copied
                return None
        return shots[(r, c)]

    def source(x: int, y: int) -> Image.Image | None:
        img = Image.new("RGB", (SEC, SEC))
        for sr in range(y // SHOT, (y + SEC - 1) // SHOT + 1):
            for sc in range(x // SHOT, (x + SEC - 1) // SHOT + 1):
                s = shot(sr, sc)
                if s is None:
                    return None
                img.paste(s, (sc * SHOT - x, sr * SHOT - y))
        return img.resize((SEC * SCALE, SEC * SCALE), Image.LANCZOS)

    total, t0, n = len(sections), time.time(), 0
    while True:
        todo = [s for s in sections if not (OUT / f"s_r{s[0]}_c{s[1]}.webp").exists()]
        if not todo:
            break
        drew = 0
        for r, c, x, y in todo:
            src = source(x, y)
            if src is None:
                continue
            out = pipe(image=src, prompt=PROMPT, width=1024, height=1024, num_inference_steps=4,
                       guidance_scale=1.0, generator=torch.Generator("cuda").manual_seed(42)).images[0]
            out.save(OUT / f"s_r{r}_c{c}.webp", quality=95)
            drew += 1
            n += 1
            if n % 25 == 0:
                done = total - len(todo) + drew
                per = (time.time() - t0) / n
                print(f"[{done}/{total}] {per:.1f}s each, ~{per * (total - done) / 60:.0f} min left", flush=True)
        if drew == 0:
            print(f"waiting for renders ({len(todo)} sections left)", flush=True)
            time.sleep(60)
    print("all sections drawn", flush=True)


if __name__ == "__main__":
    main()
