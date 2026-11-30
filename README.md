# Tiny Utrecht

An isometric paper-craft map of the whole municipality of Utrecht, after [tiny.london](https://tiny.london/how/):
about 14.4 × 10.2 km at 0.293 m per map pixel (49,152 × 34,816 map px), drawn at double size
(98,304 × 69,632 px).

## How it is made

1. **Render** (`render/`): one orthographic camera (45° tilt, 15° turn) renders Google's
   Photorealistic 3D Tiles in 2048 px shots that line up to the pixel. `node render/capture.mjs`.
   `scripts/city.py` lists the shots that cover the municipality, using its OSM border.
2. **Water** (`render/project.mjs`, `scripts/water.py`): OpenStreetMap water polygons projected
   with the same camera, used to check drawings. `scripts/boat_water.py` turns them into the
   routes of the paper boats on the site.
3. **Centre map** (`scripts/teacher.py --grid`, `scripts/assemble.py`): Gemini 3 Pro Image redraws
   the centre as pixel art in overlapping 1024 px tiles, checked against the render and OSM. The Dom
   tower, under scaffolding in Google's mesh, is patched from a hand-checked drawing.
4. **Styles** (`scripts/style_section.py`): Gemini redraws chosen centre sections in other styles
   (photo, blocks, ink, Delft, paper, storybook). They teach the LoRA below, and the site can show
   them as overlays (listed in `site/styles/index.json`).
5. **Paper-craft LoRA** (`scripts/style_pairs.py`, `scripts/train_paper.sh`): those drawings become
   training pairs for a FLUX.2 klein edit LoRA, trained locally with mflux.
6. **Whole map** (`scripts/pod_draw.py`, `scripts/pod_blend.py`): on a rented GPU server, the LoRA
   draws the whole city section by section from the renders. The sections are cross-faded and cut
   into a Deep Zoom pyramid, with plain card outside the border.
7. **Sharpening** (`scripts/upscale_tiles.py`): Real-ESRGAN (`realesrgan-x4plus-anime`, the macOS
   ncnn-vulkan build in `out/tools/realesrgan/`) sharpens the closest-zoom tiles locally, about
   3½ hours on an M-series Mac. A quarter of the original is blended back in to keep the paper grain;
   the originals are kept in `out/map_files_17_orig/`.
8. **Site** (`site/`): OpenSeadragon shows `site/map_files/`, with live Utrecht weather from
   Open-Meteo. Bump `MAP_VERSION` in `site/index.html` whenever the tiles change. The search bar
   above the frame chips (`/` focuses it) finds an address with PDOK's Locatieserver, fetches its building's LoD 2.2 model from the
   3DBAG API and draws it over the map with the renderer's camera (`CAMERA_INV`, copied from
   `render/project.mjs`; copy it again if `render/view.json` changes).

Keys go in `.env`: `GOOGLE_TILES_API_KEY`, `GEMINI_API_KEY`. Python scripts run with `uv run`,
e.g. `uv run --with pillow python scripts/upscale_tiles.py`.

## Run the site

```bash
docker build -t tiny-utrecht . && docker run -p 8080:80 tiny-utrecht
```

nginx serves `site/` and proxies `/api/weather` to Open-Meteo, cached for an hour for all visitors.

## Deploy

Every push to `main` builds the image on GHCR (`.github/workflows/deploy.yml`) and then calls the
Coolify deploy webhook with `POST`. That step needs the repo secrets `COOLIFY_WEBHOOK` and
`COOLIFY_TOKEN`.

If the webhook returns 502, the Coolify app is down even though the sites (served by
`coolify-proxy`) still work. A failed nightly self-update can leave it that way. Check
`/data/coolify/source/.upgrade-status` on the server, then start it again:

```bash
cd /data/coolify/source && docker compose --env-file .env -f docker-compose.yml -f docker-compose.prod.yml up -d --pull always --remove-orphans --force-recreate
```

## Credits

Map imagery derived from Google Photorealistic 3D Tiles (Map data ©2026 Google). Water and border
© OpenStreetMap contributors, ODbL. Buildings from the [3DBAG](https://3dbag.nl/) (CC BY 4.0),
addresses from the BAG via PDOK. Weather by Open-Meteo. Drawn with Gemini and FLUX.2 klein,
sharpened with [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN). Pipeline after Andy Coenen's
[isometric-nyc](https://github.com/cannoneyed/isometric-nyc) and Boris Starkov's tiny.london.
