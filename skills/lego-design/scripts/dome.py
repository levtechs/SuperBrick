"""dome - turn a smooth height field into a smooth LEGO surface: studs-up terraces skinned with curved slopes.

The way official sets build helmets, domes, shells, car hoods and rolling hills: the volume is stacked in
horizontal BANDS (2 or 3 plates each), every band steps in a little, and the step is covered by a slope whose
run matches the terrace width - cheese slope for a 1-stud step, 2x1 curved for 2, 3x1 / 4x1 curved for the
gentle top. Steep parts get short pieces, gentle parts long ones, so the silhouette reads as one curve.

    import dome
    from clumps import Clump
    H = dome.field(nx, nz, lambda x, z: ...)          # target top height in plates per cell (nan = empty)
    levels = [14, 16, 18, 20, 22, 25, 28]               # band boundaries: rise 2 low/steep, rise 3 high/gentle
    m = Clump(f"shell band {b}")
    dome.band(m, H, levels, b, origin=(ox, oz), colour=fn, fill="dark brown")   # one band = one clump
    m.save(f"/abs/band{b}.ops.json")                   # then edit {ops_file: ...}

Grid units: x studs right, y plates up, z studs toward the back; slopes face outward (down the field).

colour(x, z, y, kind) -> colour name for a visible piece at world stud cell (x, z) (kind 'slope'|'tile'|'fill');
use it to paint a pattern (scutes, panel lines, camouflage) across the curved surface.
"""
from __future__ import annotations

import numpy as np

from clumps import TURN, facing

SLOPES = {2: {1: [("54200", 0)], 2: [("11477", 0)]},           # rise -> run length -> [(part, lift plates)]
          3: {1: [("3024", 0), ("54200", 1)], 2: [("3023", 0), ("11477", 1)],
              3: [("50950", 0)], 4: [("61678", 0)]}}


def field(nx, nz, fn):
    """H[i, k] = fn(x, z) at cell centres (x = i + .5, z = k + .5 in grid units); nan = no cell."""
    H = np.full((nx, nz), np.nan)
    for i in range(nx):
        for k in range(nz):
            H[i, k] = fn(i + 0.5, k + 0.5)
    return H


def quantise(H, levels):
    """Each cell's top snapped down to a band level (cells below levels[0] are empty)."""
    Q = np.full(H.shape, -1, int)
    for j, L in enumerate(levels):
        Q[np.nan_to_num(H, nan=-1e9) >= L - 0.5] = j
    return Q


def _dilate(mask, r):
    out = mask.copy()
    for _ in range(r):
        o = out.copy()
        o[1:] |= out[:-1]; o[:-1] |= out[1:]; o[:, 1:] |= out[:, :-1]; o[:, :-1] |= out[:, 1:]
        o[1:, 1:] |= out[:-1, :-1]; o[:-1, :-1] |= out[1:, 1:]; o[1:, :-1] |= out[:-1, 1:]; o[:-1, 1:] |= out[1:, :-1]
        out = o
    return out


def runs(Q, j):
    """Terrace cells of band j (top exactly at level j) grouped into runs walking outward from the band-(j+1)
    core edge: [(cells inner->outer, outward dir)], plus leftover terrace cells (diagonal corners)."""
    nx, nz = Q.shape
    core = Q >= j + 1
    terr = Q == j
    used = np.zeros_like(terr)
    out = []
    for (dx, dz) in ((0, 1), (0, -1), (-1, 0), (1, 0)):
        for i in range(nx):
            for k in range(nz):
                if not core[i, k]:
                    continue
                a, b = i + dx, k + dz
                cells = []
                while 0 <= a < nx and 0 <= b < nz and terr[a, b] and not used[a, b]:
                    cells.append((a, b))
                    a, b = a + dx, b + dz
                if cells:
                    for c in cells:
                        used[c] = True
                    out.append((cells, (dx, dz)))
    left = [(i, k) for i in range(nx) for k in range(nz) if terr[i, k] and not used[i, k]]
    return out, left


def band(m, H, levels, j, origin=(0, 0), colour=None, fill="dark brown", hollow=2, top_full=True, skip=()):
    """Add band j (levels[j] .. levels[j+1]) to clumps.Clump m: its share of the hidden core, and the slope
    skin on the cells whose surface ends at levels[j]. skip = world voxels (x, y, z) to leave empty for parts
    you add yourself (e.g. a side-stud brick in the outer wall to hang a SNOT detail on). Returns notes."""
    import sculpt
    ox, oz = origin
    yb, yt = levels[j], levels[j + 1]
    rise = yt - yb
    Q = quantise(H, levels)
    colour = colour or (lambda x, z, y, kind: "reddish brown")
    notes = []
    # 1. core: cells that rise above this band, kept as a ring near every higher band's edge (hollow inside)
    core = Q >= j + 1
    keep = np.zeros_like(core)
    for jj in range(j + 1, len(levels)):
        hi = Q >= jj + 1 if jj + 1 < len(levels) else np.zeros_like(core)
        keep |= core & _dilate(~hi, hollow)
    if top_full and j + 1 == len(levels) - 1:
        keep = core
    occ = np.zeros((Q.shape[0], rise, Q.shape[1]), bool)
    occ[:, :, :] = keep[:, None, :]
    for (x, y, z) in skip:
        if yb <= y < yt and 0 <= x - ox < occ.shape[0] and 0 <= z - oz < occ.shape[2]:
            occ[x - ox, y - yb, z - oz] = False
    # faces of the core that no slope covers (outer neighbour lower than this band) are visible: paint them
    lower = np.ones((Q.shape[0] + 2, Q.shape[1] + 2), bool)
    lower[1:-1, 1:-1] = Q <= j - 1
    vis = core & (lower[2:, 1:-1] | lower[:-2, 1:-1] | lower[1:-1, 2:] | lower[1:-1, :-2])
    palette, col = [fill], np.zeros(occ.shape, int)
    for i, k in zip(*np.nonzero(vis)):
        for y in range(rise):
            c = colour(ox + i, oz + k, yb + y, "fill")
            if c not in palette:
                palette.append(c)
            col[i, y, k] = palette.index(c)
    if occ.any():
        sculpt.fill(occ, col=col, palette=tuple(palette), at=(ox, yb, oz), model=m, step_per_layer=False)
    # 2. skin: slopes over the terrace runs (inner cells), tiles on whatever a run is too long for.
    # A skin piece over a carved cell would stand on nothing: those cells stay open for the hand-built part.
    table = SLOPES[rise]
    longest = max(table)
    carved = {(x, z) for (x, y, z) in skip if yb <= y < yt}
    rs, left = runs(Q, j)
    rs = [([c for c in cells if (ox + c[0], oz + c[1]) not in carved], d) for cells, d in rs]
    rs = [(cells, d) for cells, d in rs if cells]
    left = [c for c in left if (ox + c[0], oz + c[1]) not in carved]
    for cells, d in rs:
        L = min(len(cells), longest)
        while L not in table:
            L -= 1
        piece = cells[:L]
        xs = [c[0] for c in piece]; zs = [c[1] for c in piece]
        corner = (ox + min(xs), None, oz + min(zs))
        col = colour(ox + piece[0][0], oz + piece[0][1], yb, "slope")
        for part, lift in table[L]:
            if part in ("3023",):
                rot = TURN if d[0] == 0 else None
            else:
                rot = facing(*d)
            m.put(part, col if part not in ("3023", "3024") else fill, (corner[0], yb + lift, corner[2]), rot)
        for (a, b) in cells[L:]:
            m.put("3070b", colour(ox + a, oz + b, yb, "tile"), (ox + a, yb, oz + b))
    for (a, b) in left:                       # diagonal corner cells: a cheese slope facing the steeper axis
        gx = np.nan_to_num(H[min(a + 1, H.shape[0] - 1), b] - H[max(a - 1, 0), b], nan=0)
        gz = np.nan_to_num(H[a, min(b + 1, H.shape[1] - 1)] - H[a, max(b - 1, 0)], nan=0)
        d = ((-1 if gx > 0 else 1), 0) if abs(gx) >= abs(gz) else (0, (-1 if gz > 0 else 1))
        col = colour(ox + a, oz + b, yb, "slope")
        if rise == 3:
            m.put("3024", fill, (ox + a, yb, oz + b))
        m.put("54200", col, (ox + a, yb + rise - 2, oz + b), facing(*d))
    return notes
