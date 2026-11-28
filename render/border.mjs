// Projects Utrecht's municipal border (OSM relation, ../data/osm_municipality.json) into canvas
// pixels with the renderer's camera. out: ../data/border_px.json (rings of [x, y])
import { readFileSync, writeFileSync } from "node:fs";
import { toPixel } from "./project.mjs";

const GROUND_HEIGHT_M = 44; // same as the canal water: the city is flat
const osm = JSON.parse(readFileSync(new URL("../data/osm_municipality.json", import.meta.url)));
const parts = osm.elements[0].members.filter((m) => m.type === "way" && m.role === "outer")
  .map((m) => m.geometry.map((p) => toPixel(p.lat, p.lon, GROUND_HEIGHT_M).map((n) => Math.round(n * 10) / 10)));
writeFileSync(new URL("../data/border_px.json", import.meta.url), JSON.stringify(parts));
const all = parts.flat();
const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
console.log(JSON.stringify({ parts: parts.length, minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys), maxY: Math.max(...ys) }));
