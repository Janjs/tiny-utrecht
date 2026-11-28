"""Where the paper boats sail: the middle lines of the OSM water, as a graph for the site.

The water is drawn on a grid of CELL × CELL centre pixels, thinned to a one-cell skeleton, and traced
into edges between junctions and dead ends. Short side spurs that thinning leaves are pruned, chains
are merged, and each edge is smoothed and simplified.

site/boats.json: {"nodes": [[x, y], ...], "edges": [[from, to, [x, y, half_width, x, y, half_width, ...]], ...]}
in centre pixels; half_width is how far that point is from the bank.

usage: uv run --with numpy --with pillow --with scikit-image python scripts/boat_water.py
"""

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from skimage.morphology import disk, skeletonize

from water import _join

ROOT = Path(__file__).resolve().parent.parent
CELL = 4
SPUR = 16        # dead-end branches shorter than this many cells are thinning noise
MIN_PART = 60    # drop bits of water whose middle line is shorter than this many cells
NBRS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def water_grid():
    polys = json.loads((ROOT / "data/water_px.json").read_text())
    pts = np.array([pt for p in polys for r in p["outer"] for pt in r])
    x0, y0 = np.floor(pts.min(0) / CELL).astype(int) * CELL
    x1, y1 = np.ceil(pts.max(0) / CELL).astype(int) * CELL
    mask = Image.new("L", ((x1 - x0) // CELL, (y1 - y0) // CELL), 0)
    draw = ImageDraw.Draw(mask)
    for key, fill in (("outer", 255), ("inner", 0)):
        for p in polys:
            for r in _join(p[key]):
                if len(r) > 2:
                    draw.polygon([((x - x0) / CELL, (y - y0) / CELL) for x, y in r], fill=fill)
    m = np.asarray(mask) > 127
    m = ndimage.binary_opening(ndimage.binary_closing(m, disk(1)), disk(1))  # smooth the banks: fewer spurs
    return m, int(x0), int(y0)


def trace(sk):
    """Edges of the skeleton between node pixels (anything but a plain two-neighbour pixel)."""
    h, w = sk.shape
    on = lambda y, x: 0 <= y < h and 0 <= x < w and sk[y, x]
    deg = ndimage.convolve(sk.astype(np.uint8), np.ones((3, 3), np.uint8), mode="constant") - 1
    deg[~sk] = 0
    is_node = sk & (deg != 2)
    labels, _ = ndimage.label(is_node, structure=np.ones((3, 3)))
    edges, seen = [], set()

    def walk(start, nxt):
        path, prev, cur = [start, nxt], start, nxt
        while not is_node[cur]:
            seen.add(cur)
            step = [(cur[0] + dy, cur[1] + dx) for dy, dx in NBRS
                    if on(cur[0] + dy, cur[1] + dx) and (cur[0] + dy, cur[1] + dx) != prev
                    and (cur[0] + dy, cur[1] + dx) not in path[-3:]]
            if not step:
                break
            prev, cur = cur, step[0]
            path.append(cur)
            if cur == start:
                break
        return path

    for y, x in zip(*np.nonzero(is_node)):
        for dy, dx in NBRS:
            q = (y + dy, x + dx)
            if not on(*q) or (is_node[q] and labels[q] == labels[y, x]) or q in seen:
                continue
            if is_node[q] and (q, (y, x)) in seen:
                continue
            path = walk((y, x), q)
            if is_node[q]:
                seen.add(((y, x), q))
            edges.append(path)
    # rings with no node at all (a round pond)
    for y, x in zip(*np.nonzero(sk & ~is_node)):
        if (y, x) in seen:
            continue
        is_node[y, x] = True
        labels[y, x] = labels.max() + 1
        nxt = next((y + dy, x + dx) for dy, dx in NBRS if on(y + dy, x + dx))
        edges.append(walk((y, x), nxt))
    return edges, labels


def build_graph(edges, labels):
    """Edges as lists of cells between node ids; node ids are clusters of node pixels."""
    graph = []
    for path in edges:
        a, b = labels[path[0]], labels[path[-1]]
        if len(path) < 2 or (a == b and len(path) < 8):
            continue
        graph.append([int(a), int(b), path])
    return graph


def degrees(graph):
    d = defaultdict(int)
    for a, b, _ in graph:
        d[a] += 1
        d[b] += 1
    return d


def prune(graph):
    for _ in range(6):
        d = degrees(graph)
        keep = [e for e in graph if not ((d[e[0]] == 1 or d[e[1]] == 1) and len(e[2]) < SPUR and d[e[0]] + d[e[1]] > 2)]
        if len(keep) == len(graph):
            break
        graph = merge(keep)
    return graph


def merge(graph):
    """Join edges through nodes that have exactly two edges, so a canal is one smooth line."""
    graph = [list(e) for e in graph]
    while True:
        d = degrees(graph)
        node = next((n for n, k in d.items() if k == 2 and sum(e[0] == n or e[1] == n for e in graph) == 2
                     and not any(e[0] == e[1] == n for e in graph)), None)
        if node is None:
            return graph
        i, j = [k for k, e in enumerate(graph) if node in (e[0], e[1])]
        e, f = graph[i], graph[j]
        p = e[2] if e[1] == node else e[2][::-1]
        q = f[2] if f[0] == node else f[2][::-1]
        start = e[0] if e[1] == node else e[1]
        end = f[1] if f[0] == node else f[0]
        joined = [start, end, p + q[1:]]
        graph = [g for k, g in enumerate(graph) if k not in (i, j)] + [joined]


def components(graph):
    parent = {}
    find = lambda n: n if parent.setdefault(n, n) == n else find(parent[n])
    for a, b, _ in graph:
        parent[find(a)] = find(b)
    size = defaultdict(int)
    for a, _, p in graph:
        size[find(a)] += len(p)
    return [e for e in graph if size[find(e[0])] >= MIN_PART]


def simplify(pts, eps):
    """Ramer–Douglas–Peucker on an (n, k) array, by its first two columns."""
    if len(pts) < 3:
        return pts
    a, b = pts[0, :2], pts[-1, :2]
    ab = b - a
    n = np.hypot(*ab)
    rel = pts[:, :2] - a
    d = np.abs(ab[0] * rel[:, 1] - ab[1] * rel[:, 0]) / n if n else np.hypot(*rel.T)
    i = int(np.argmax(d))
    if d[i] < eps:
        return pts[[0, -1]]
    return np.vstack([simplify(pts[: i + 1], eps)[:-1], simplify(pts[i:], eps)])


def main() -> None:
    water, x0, y0 = water_grid()
    dist = ndimage.distance_transform_edt(water) * CELL
    sk = skeletonize(water)
    edges, labels = trace(sk)
    graph = components(prune(merge(build_graph(edges, labels))))

    # node positions: the mean of their pixels; edges start and end exactly there
    used = sorted({n for a, b, _ in graph for n in (a, b)})
    ids = {n: i for i, n in enumerate(used)}
    centres = ndimage.center_of_mass(np.ones_like(labels), labels, used)
    px = lambda cy, cx: ((cx + 0.5) * CELL + x0, (cy + 0.5) * CELL + y0)
    nodes = [[round(v) for v in px(*c)] for c in centres]

    out = []
    for a, b, path in graph:
        cells = np.array(path, float)
        # smooth: a moving average along the line, ends kept
        if len(cells) > 6:
            k = np.ones(7) / 7
            sm = np.column_stack([np.convolve(np.pad(cells[:, i], 3, mode="edge"), k, "valid") for i in (0, 1)])
            sm[0], sm[-1] = cells[0], cells[-1]
            cells = sm
        half = [dist[int(round(cy)), int(round(cx))] for cy, cx in cells]
        xy = np.array([px(cy, cx) + (hw,) for (cy, cx), hw in zip(cells, half)])
        xy[0, :2], xy[-1, :2] = nodes[ids[a]], nodes[ids[b]]
        xy = simplify(xy, 2.0)
        out.append([ids[a], ids[b], [round(v) for row in xy for v in row]])

    (ROOT / "site/boats.json").write_text(json.dumps({"nodes": nodes, "edges": out}, separators=(",", ":")) + "\n")
    length = sum(np.hypot(*np.diff(np.array(e[2]).reshape(-1, 3)[:, :2], axis=0).T).sum() for e in out)
    print(f"{len(nodes)} nodes, {len(out)} edges, {length / 1000:.0f}k px of canal")


if __name__ == "__main__":
    main()
