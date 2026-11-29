"""Heightmap -> legal terrain: islands, cliffs, hills, rock bases for dioramas.

One way to get the big landscape mass done quickly so the effort goes into the details on top. It is a
starting point, not a style: hand-place hero rocks, plants and story clumps on what it gives you.

    import sys; sys.path.insert(0, "<skill>/scripts")
    from clumps import Clump
    import terrain as T
    H = np.zeros((nx, nz), int)                      # plates of terrain per stud column (0 = none)
    H[T.poly_mask(nx, nz, outline)] = 6
    H = T.cliff(H, plateau_mask, top=12, falloff=(9, 5, 2), noise_amp=2, rng=rng)
    m = Clump("island")
    tops = T.build(m, H, at=(0, 2, 0), side=T.strata(rng), top=lambda x, z: "green", rng=rng)
    m.save("/abs/island.ops.json")                   # then edit {ops_file: "/abs/island.ops.json"}

Grid units throughout: x studs right, y plates up, z studs toward the back; H[x, z] per stud column.

What it does
  * fills every column up to its height with a bonded, hollow brick/plate fill (sculpt.fill);
  * colours sides by `side(x, y, z)` (e.g. strata: colour by course + a slow noise -> layered rock) and the
    top plate of each column by `top(x, z)` (grass, sand, rock);
  * caps a share (`density`) of the cliff-edge cells with slopes whose high end points inland (45/65/75
    degree slopes picked by how far the ground drops), plus cheese slopes on single edge cells, so edges
    read as broken rock instead of a stepped wedding cake. Too many caps = gravel; leave flat runs between. Caps are optional
    parts: SuperBrick leaves out any that would clash with what is already built. Turn caps off (caps=False)
    where you will place hand-built details.
Returns the top surface height (plates, absolute) per column including caps, for placing things on top.
"""
from __future__ import annotations

import numpy as np

from clumps import Clump, facing
from sculpt import fill

NB = ((1, 0), (-1, 0), (0, 1), (0, -1))


def poly_mask(nx, nz, pts):
    """Cells (x, z) whose centre is inside polygon pts [(x, z), ...] (stud units)."""
    xs, zs = np.meshgrid(np.arange(nx) + 0.5, np.arange(nz) + 0.5, indexing="ij")
    inside = np.zeros((nx, nz), bool)
    n = len(pts)
    for i in range(n):
        (x1, z1), (x2, z2) = pts[i], pts[(i + 1) % n]
        cond = ((z1 > zs) != (z2 > zs))
        xint = (x2 - x1) * (zs - z1) / (z2 - z1 + 1e-12) + x1
        inside ^= cond & (xs < xint)
    return inside


def noise(nx, nz, scale=4.0, rng=None):
    """Smooth value noise in [0, 1) with features ~`scale` studs across."""
    rng = rng or np.random.default_rng(0)
    gx, gz = int(nx / scale) + 3, int(nz / scale) + 3
    g = rng.random((gx, gz))
    xs, zs = np.arange(nx) / scale, np.arange(nz) / scale
    x0, z0 = xs.astype(int), zs.astype(int)
    tx, tz = (xs - x0)[:, None], (zs - z0)[None, :]
    tx, tz = tx * tx * (3 - 2 * tx), tz * tz * (3 - 2 * tz)
    a, b = g[x0][:, z0], g[x0 + 1][:, z0]
    c, d = g[x0][:, z0 + 1], g[x0 + 1][:, z0 + 1]
    return (a * (1 - tx) + b * tx) * (1 - tz) + (c * (1 - tx) + d * tx) * tz


def cliff(H, plateau, top, falloff=(9, 5, 2), noise_amp=2, rng=None):
    """Heights for the ring between `plateau` (mask, height `top`) and the outline (cells where H > 0):
    falloff[k] = height k+1 studs out from the plateau; +- noise_amp plates of jitter (kept >= 1)."""
    from scipy.ndimage import distance_transform_cdt
    rng = rng or np.random.default_rng(0)
    H = H.copy()
    d = distance_transform_cdt(~plateau, metric="chessboard")
    ring = (H > 0) & ~plateau
    for (x, z) in zip(*np.nonzero(ring)):
        k = min(int(d[x, z]) - 1, len(falloff) - 1)
        H[x, z] = max(1, falloff[k] + int(rng.integers(-noise_amp, noise_amp + 1)))
    H[plateau] = top
    return H


def strata(rng=None, bands=((0, "dark bluish gray"), (5, "light bluish gray"), (16, "dark tan")),
           accents=(("dark bluish gray", 0.08), ("sand green", 0.03)), wobble=3, scale=5.0, size=64):
    """side(x, y, z) colour function for rock: colour by HEIGHT BAND (dark wet rock low, lighter dry rock
    above, ...), the band edges wobbling +-`wobble` plates with a slow noise so strata read as natural
    layers; plus rare accent patches (slow noise too, so they come out as patches, not confetti).
    bands: ((from_plate, colour), ...) in absolute plates."""
    rng = rng or np.random.default_rng(0)
    nb = noise(size, size, scale, rng)
    na = noise(size, size, scale * 0.6, rng)
    acc = []
    for c, p in accents:
        acc.append((c, p, noise(size, size, scale * 0.5, rng)))

    def side(x, y, z):
        yy = y + (nb[x % size, z % size] - 0.5) * 2 * wobble
        colour = bands[0][1]
        for y0, c in bands:
            if yy >= y0:
                colour = c
        for c, p, n in acc:
            if n[(x + 3 * (y // 3)) % size, z % size] > 1 - p * 2.2 and na[x % size, z % size] > 0.5:
                colour = c
        return colour
    return side


SLOPES = (("3040b", 3), ("60481a", 6), ("4460b", 9))


def _rot_to(d):
    """Rotation that turns a slope's downhill side to face direction d=(dx, dz)."""
    return facing(*d)


def build(m: Clump, H, at=(0, 0, 0), side=None, top=None, hollow=2, caps=True, cap_mask=None, rng=None,
          cap_colour=None, cheese=0.2, density=0.55):
    """Fill the heightmap and cap the cliff edges. Returns absolute top heights per column (with caps)."""
    rng = rng or np.random.default_rng(0)
    side = side or strata(rng)
    top = top or (lambda x, z: "dark bluish gray")
    H = np.asarray(H, int)
    nx, nz = H.shape
    ny = int(H.max())
    occ = np.zeros((nx, ny, nz), bool)
    names, col = [], np.zeros((nx, ny, nz), int)

    def idx(c):
        if c not in names:
            names.append(c)
        return names.index(c)
    for x in range(nx):
        for z in range(nz):
            h = H[x, z]
            for y in range(h):
                occ[x, y, z] = True
                col[x, y, z] = idx(top(x, z) if y == h - 1 else side(x, y + at[1], z))
    fill(occ, col, names, hollow=hollow, at=at, model=m)
    tops = np.where(H > 0, H + at[1], -1)
    if not caps:
        return tops
    m.step("rock caps")
    cap_mask = np.ones((nx, nz), bool) if cap_mask is None else cap_mask
    used = np.zeros((nx, nz), bool)
    order = list(zip(*np.nonzero((H > 0) & cap_mask)))
    rng.shuffle(order)
    cap_colour = cap_colour or (lambda x, z: side(x, H[x, z] + at[1], z))

    def h(x, z):
        return H[x, z] if 0 <= x < nx and 0 <= z < nz else 0
    for x, z in order:
        if used[x, z]:
            continue
        drops = [(h(x, z) - h(x + dx, z + dz), (dx, dz)) for dx, dz in NB]
        drop, d = max(drops)
        if drop < 3 or rng.random() > density:
            continue
        ix, iz = x - d[0], z - d[1]                       # inland neighbour, same level -> a 2-long slope
        if 0 <= ix < nx and 0 <= iz < nz and h(ix, iz) == h(x, z) and not used[ix, iz] and cap_mask[ix, iz] \
                and rng.random() > cheese:
            fits = [(p, t) for p, t in SLOPES if t <= max(3, drop + 3)]
            p, t = fits[int(rng.integers(len(fits)))]
            r = _rot_to(d)
            c = (min(x, ix), int(H[x, z] + at[1]), min(z, iz))
            m.put(p, cap_colour(x, z), (c[0] + at[0], c[1], c[2] + at[2]), r, optional=True)
            used[x, z] = used[ix, iz] = True
            tops[x, z] = tops[ix, iz] = c[1] + t
            continue
        r = _rot_to(d)
        m.put("54200", cap_colour(x, z), (x + at[0], int(H[x, z] + at[1]), z + at[2]), r, optional=True)
        used[x, z] = True
        tops[x, z] += 2
    return tops
