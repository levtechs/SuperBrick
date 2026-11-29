"""Voxels -> a legal, bonded fill of bricks and plates: the boring 80% of a sculpture, a building mass or a
landscape, so the design effort goes into surfaces, silhouette and detail instead of filler.

    import sys; sys.path.insert(0, "<skill>/scripts")
    from blockout import *          # Blockout, box, sphere, ...
    from sculpt import fill, heightmap

    occ, col, lo, step = bo.voxels()                       # 1 stud x 1 plate x 1 stud cells
    palette = [c for _, c, _ in bo.parts]                  # colour of each blockout part
    c = fill(occ, col, palette, hollow=2, at=(0, 0, 0))    # a clumps.Clump; cells -> parts
    c.save("/abs/mass.ops.json")                           # then edit {ops_file: "/abs/mass.ops.json"}

Rules it follows (what a human would do for a fill):
  * bricks where three plate-layers of the same colour line up on a brick course, plates elsewhere;
  * biggest part that fits first; long direction alternates every layer/course so seams never stack;
  * `hollow=k` keeps a shell k studs thick (k*2.5 plates top and bottom) - big sculptures are hollow;
  * cells are SuperBrick grid units: x studs right, y PLATES up, z studs (toward the back), offset by `at`.
The result is only a starting point: the edit's check reports what the greedy cover leaves unbonded
(FLOATING islands under overhangs, LOOSE pieces), then replace the stepped surfaces with slopes/curves/SNOT
skins. Big fills: one layer band per clump (fill(..., at=...) on a slice of occ), so each edit stays readable.
"""
from __future__ import annotations

import numpy as np

from clumps import Clump, TURN

# (short, long) studs -> part.  Unturned LDraw parts lie long LEFT-RIGHT (x); turned ones run along z.
PLATES = {(1, 1): "3024", (1, 2): "3023", (1, 3): "3623", (1, 4): "3710", (1, 6): "3666", (1, 8): "3460",
          (1, 10): "4477", (1, 12): "60479", (2, 2): "3022", (2, 3): "3021", (2, 4): "3020", (2, 6): "3795",
          (2, 8): "3034", (2, 10): "3832", (2, 12): "2445", (2, 16): "4282", (4, 4): "3031", (4, 6): "3032",
          (4, 8): "3035", (4, 10): "3030", (4, 12): "3029", (6, 6): "3958", (6, 8): "3036", (6, 10): "3033",
          (6, 12): "3028", (6, 14): "3456", (6, 16): "3027", (8, 8): "41539", (8, 16): "92438"}
BRICKS = {(1, 1): "3005", (1, 2): "3004", (1, 3): "3622", (1, 4): "3010", (1, 6): "3009", (1, 8): "3008",
          (1, 10): "6111", (1, 12): "6112", (2, 2): "3003", (2, 3): "3002", (2, 4): "3001", (2, 6): "2456",
          (2, 8): "3007", (2, 10): "3006"}


def _usable(table):
    # biggest area first, then the longer one
    return sorted(table.items(), key=lambda kv: (-kv[0][0] * kv[0][1], -kv[0][1]))


_PL, _BR = None, None


def _tables():
    global _PL, _BR
    if _PL is None:
        _PL, _BR = _usable(PLATES), _usable(BRICKS)
    return _PL, _BR


def shell(occ, k):
    """Keep cells within k studs (x/z) or ~2.5k plates (y) of the outside."""
    from scipy.ndimage import binary_erosion
    if not k:
        return occ.copy()
    ky = max(1, int(round(k * 2.5)))
    st = np.zeros((2 * k + 1, 2 * ky + 1, 2 * k + 1), bool)
    st[k, :, k] = True
    st[:, ky, :] = True                                  # a cross: distance per axis
    inner = binary_erosion(occ, structure=st, border_value=0)
    return occ & ~inner


def _cover(mask, table, prefer_x, below=None):
    """Greedy rectangle cover of a 2-D mask[x, z]. Returns [(x, z, sx, sz)].
    `below[x, z]` = id of the part under each cell (-1 none): among the parts that fit at a cell, prefer one
    that rests on something, then one that bridges more parts below (bonding), then the biggest."""
    rects = []
    mask = mask.copy()
    nx, nz = mask.shape
    order = [(x, z) for x in range(nx) for z in range(nz)] if prefer_x else [(x, z) for z in range(nz) for x in range(nx)]
    for x, z in order:
        if not mask[x, z]:
            continue
        best = None
        for k, ((a, b), _) in enumerate(table):
            for o, (sx, sz) in enumerate(((b, a), (a, b)) if prefer_x else ((a, b), (b, a))):
                if x + sx <= nx and z + sz <= nz and mask[x:x + sx, z:z + sz].all():
                    if below is not None:
                        ids = below[x:x + sx, z:z + sz]
                        n = len(np.unique(ids[ids >= 0]))
                    else:
                        n = 1
                    key = (n > 0, min(n, 3), a * b, -o)
                    if best is None or key > best[0]:
                        best = (key, sx, sz)
        _, sx, sz = best
        mask[x:x + sx, z:z + sz] = False
        rects.append((x, z, sx, sz))
    return rects


def _part_for(table, sx, sz):
    a, b = sorted((sx, sz))
    for (pa, pb), p in table:
        if (pa, pb) == (a, b):
            return p, (sz > sx)                           # turned when the long side runs front-back
    raise KeyError((sx, sz))


def fill(occ, col=None, palette=("light bluish gray",), hollow=None, bricks=True, at=(0, 0, 0),
         model: Clump | None = None, title="fill", step_per_layer=True):
    """Fill voxels with parts. occ[x, y, z] (y = plates), col[x, y, z] indexes `palette`."""
    occ = np.asarray(occ, bool)
    col = np.zeros(occ.shape, int) if col is None else np.asarray(col)
    if hollow:
        occ = shell(occ, hollow)
    PL, BR = _tables()
    m = model if model is not None else Clump(title)
    nx, ny, nz = occ.shape
    left = occ.copy()
    ids = np.full(occ.shape, -1)                          # which placed part fills each cell
    ax, ay, az = at
    n = 0
    for y in range(ny):
        if step_per_layer:
            m.step(f"layer {y + ay}")
        course = (y + ay) // 3
        below = ids[:, y - 1, :] if y > 0 else None
        for c in np.unique(col[:, y, :][left[:, y, :]]):
            prefer_x = (y % 2 == 0)
            if bricks and (y + ay) % 3 == 0 and y + 2 < ny:
                prefer_x = (course % 2 == 0)
                m3 = left[:, y, :] & left[:, y + 1, :] & left[:, y + 2, :]
                m3 &= (col[:, y, :] == c) & (col[:, y + 1, :] == c) & (col[:, y + 2, :] == c)
                for x, z, sx, sz in _cover(m3, BR, prefer_x, below):
                    p, turned = _part_for(BR, sx, sz)
                    m.put(p, palette[c], (x + ax, y + ay, z + az), TURN if turned else None)
                    left[x:x + sx, y:y + 3, z:z + sz] = False
                    ids[x:x + sx, y:y + 3, z:z + sz] = n
                    n += 1
            mask = left[:, y, :] & (col[:, y, :] == c)
            for x, z, sx, sz in _cover(mask, PL, prefer_x, below):
                p, turned = _part_for(PL, sx, sz)
                m.put(p, palette[c], (x + ax, y + ay, z + az), TURN if turned else None)
                ids[x:x + sx, y, z:z + sz] = n
                n += 1
            left[:, y, :] &= ~(col[:, y, :] == c)
    m.cells = ids                                         # for callers that want to look up a part by cell
    return m


def heightmap(occ):
    """Top surface height (plates) per stud column, -1 where empty: print it to plan slopes on a terrace."""
    occ = np.asarray(occ, bool)
    ny = occ.shape[1]
    top = np.where(occ.any(1), ny - 1 - np.argmax(occ[:, ::-1, :], axis=1), -1)
    return top


def print_heightmap(occ):
    top = heightmap(occ)
    for z in range(top.shape[1]):
        print(" ".join(f"{v:2d}" if v >= 0 else " ." for v in top[:, z]))
