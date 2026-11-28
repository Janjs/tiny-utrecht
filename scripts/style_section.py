"""Redraw one 1024 px section of the map in other styles, to overlay on the site.

One Gemini image per style, at 2K (two image pixels per map pixel). Drawings are kept in
out/styles/ and not redrawn while they exist; site/styles/ gets WebPs and the
index.json the site reads to know which sections have which styles.

usage: style_section.py <section> [style ...]     e.g. style_section.py dom
       delete out/styles/<section>_<style>.png to draw it again
"""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from google import genai
from google.genai import errors, types
from PIL import Image

import gemini_redraw  # noqa: F401  loads .env

ROOT = Path(__file__).resolve().parent.parent
OUT, SITE = ROOT / "out/styles", ROOT / "site/styles"
MODEL = "gemini-3-pro-image"
SIZE = 1024

# top-left in map pixels, as in site/index.html
SECTIONS = {
    "dom": (4208, 2488),
    "oudegracht": (3968, 3588),
    "nieuwegracht": (4923, 3753),
    "station": (1488, 2448),
    "park": (6438, 188),
    "residential": (6488, 1588),
    "lombok": (388, 1188),
    "oost": (6688, 4688),
    "wilhelminapark": (8288, 4128),
}
NOTES = {
    "dom": "The second image shows the tall tower in the centre under scaffolding. Follow the first image "
           "for it: a slender Gothic stone tower with open lantern arches and NO scaffolding.",
}

STYLES = {
    "photo": """PHOTOREALISTIC. A razor-sharp aerial photograph taken with a tilt lens on a clear early evening.
Low warm sun from the left, long soft shadows to the right, cool blue light in the shade. Real materials:
individual clay tiles, weathered slate, brick courses, glass reflections, real tree foliage, dark canal water with
soft reflections of the facades. Crisp architectural photography, not a game render, not a 3D scan, no melted
geometry, no pixel art, no outlines.""",
    "blocks": """COLOUR BLOCK. A mid-century screen-printed poster made only of big flat shapes. NO outlines at all.
Every roof plane, wall and street is one single solid colour with razor-clean edges. Only light side / shadow side.
Simplify hard: drop tiles, chimneys, small windows and clutter; keep only the silhouettes, roof planes
and a few simple window rectangles on landmark buildings. Use only these colours: coral red #F2553D, mustard #F2B63C,
blush pink #F6B7A9, cream #FBEED5, teal #1F8A8C, deep navy #17294D, sage green #7FA878. Roofs are mostly coral,
mustard, pink and navy; walls cream, shaded walls navy; canal teal; trees sage circles; streets cream.
No texture, no gradients, no dithering.""",
    "ink": """THICK INK LINES. A bold hand-inked comic-book panel. Heavy black brush outlines around every building,
roof edge, tree and canal wall (very thick, about 8 to 10 pixels at this size for outlines, thinner 3 to 4 pixel
lines inside for windows, roof ridges and a few roof tile marks). Slightly wobbly, confident hand-drawn line.
Solid black fills for the deepest shadows. Inside the lines: flat bright cheerful colours, orange-red roofs, warm
white and ochre walls, blue-grey slate, grass-green trees, turquoise canal. No gradients, no pixel art, no photo texture.""",
    "delft": """DELFT BLUE. Hand-painted Dutch Delftware tile. Cobalt blue pigment on glossy milky-white tin glaze,
and no other colour. Fine dark blue brush contours, translucent blue washes in four or five strengths for shaded walls
and roofs, visible brush strokes, dabbed stippled foliage, canal as horizontal brush strokes. Plenty of bare
white glaze on sunlit walls and streets, slight bleeding of the pigment, faint hairline crackle in the glaze.
One continuous painting: no tile grid, no border, no ornaments.""",
    "paper": """PAPER CRAFT. A real tabletop model of the city made of cut and folded coloured paper and card, photographed in
a studio with soft light from the upper left. Every building is a small folded paper box with crisp creased edges, slight
paper grain, visible paper thickness and tiny soft contact shadows. Windows are small cut-outs or glued rectangles. Trees are
clusters of layered cut paper leaves, canal is layers of teal paper set lower than the streets. Slightly muted,
playful palette: terracotta, salmon, cream, dusty blue, charcoal, sage. Clearly handmade paper, not
a drawing, not pixel art, not plastic.""",
    "storybook": """TODDLER PICTURE BOOK, in the spirit of mid-century Dutch children's books from Utrecht. Radically simple.
Every shape is closed by one even, thick, matte black line (about 8 pixels at this size, the same weight everywhere,
drawn slowly by hand with a faint tremble, rounded corners). Inside the lines only solid flat poster paint, no shading,
no shadows, no texture, no gradients. Use only these colours: warm red #E2231A, sunny yellow #FFCB05, clear blue #0072BC,
leaf green #00924A, warm brown #9C5B2E, light grey #C9C9C4 and pure white. Roofs red, yellow, blue or brown; walls mostly white; canal blue;
trees plain round green shapes; streets white or light grey. A house is a wall, a roof and one or two plain rectangles for
windows. Merge the many tiny roofs of a block into fewer, larger, simple houses, but keep every block, street,
canal, church and the tower at the same position and size. The tower is a few stacked simple shapes with arches.
Calm, gentle, lots of empty flat colour. Buildings, trees, streets and water only: no animals, no characters, no faces.""",
}

PROMPT = """The first image is an isometric map of part of Utrecht, seen from above at 45 degrees. It gives the LAYOUT:
where everything is. The second image is a 3D render of exactly the same view, for real detail of the buildings.
{note}

Redraw this exact view in a completely different style. Copy the LAYOUT only. Do not keep the look of either image.

STYLE: {style}

LAYOUT RULES:
1. Same camera, same framing, same scale. Every street, canal, building, roof ridge and tree stays at the same position and
   size, because your image is laid over the map and has to line up with it at all four edges.
2. Orthographic view: no perspective, no horizon, no vanishing points, no depth-of-field blur, no vignette.
3. Add no landmarks, people, cars, boats, text, frame or border. The picture runs to all four edges.
4. The same style and care everywhere in the image, corners included.

Return one square image."""


def draw(section: str, style: str) -> str:
    dst = OUT / f"{section}_{style}.png"
    if not dst.exists():
        x, y = SECTIONS[section]
        box = (x, y, x + SIZE, y + SIZE)
        prompt = PROMPT.format(note=NOTES.get(section, ""), style=STYLES[style])
        layout, render = (
            Image.open(ROOT / p).convert("RGB").crop(box).resize((2048, 2048), Image.LANCZOS)
            for p in ("out/map_full.png", "out/render_full.png")
        )
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        resp = client.models.generate_content(
            model=MODEL,
            contents=[layout, render, prompt],
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE", "TEXT"],
                image_config=types.ImageConfig(aspect_ratio="1:1", image_size="2K"),
            ),
        )
        parts = (resp.candidates[0].content.parts if resp.candidates and resp.candidates[0].content else None) or []
        data = next((p.inline_data.data for p in parts if p.inline_data), None)
        if data is None:
            return f"{section}_{style}: NO IMAGE {resp.candidates and resp.candidates[0].finish_reason}"
        Image.open(BytesIO(data)).convert("RGB").resize((2048, 2048), Image.LANCZOS).save(dst)
    web = SITE / f"{section}_{style}.webp"
    Image.open(dst).save(web, quality=88, method=6)
    return f"{section}_{style}: {web.stat().st_size / 1e6:.2f} MB"


def write_index() -> None:
    # a style drawn over the whole map (site/styles/<style>_files/, from paper_map.py + make_dzi.py)
    # replaces its single sections
    whole = [k for k in STYLES if (SITE / f"{k}_files").is_dir()]
    index = [
        {"id": s, "x": x, "y": y, "styles": [k for k in STYLES if k not in whole and (SITE / f"{s}_{k}.webp").exists()]}
        for s, (x, y) in SECTIONS.items()
    ]
    index += [{"id": "map", "x": 0, "y": 0, "w": 10240, "tiles": f"styles/{k}_files/", "styles": [k],
               "v": int((SITE / f"{k}_files").stat().st_mtime)} for k in whole]
    (SITE / "index.json").write_text(json.dumps([e for e in index if e["styles"]], indent=1) + "\n")


if __name__ == "__main__":
    Image.MAX_IMAGE_PIXELS = None
    section, *styles = sys.argv[1:]
    OUT.mkdir(parents=True, exist_ok=True)
    SITE.mkdir(parents=True, exist_ok=True)

    def safe(style: str) -> str:
        try:
            return draw(section, style)
        except errors.APIError as e:
            return f"{section}_{style}: FAILED {e.code} {e.message}"

    with ThreadPoolExecutor(5) as pool:
        for line in pool.map(safe, styles or STYLES):
            print(line, flush=True)
    write_index()
