#!/usr/bin/env python3
"""Blockout: a quick 3D reference of the subject, built from smooth primitives, BEFORE any bricks.

Use it to settle proportions, scale and colour blocking; to see what the subject looks like at brick
resolution (does a 1-stud detail even exist at this scale?); to slice it into layer maps; and at the end to
compare the LEGO model's silhouettes against it (look at both projects from the same views).

    import sys; sys.path.insert(0, "<skill>/scripts")
    from blockout import *

    s = Blockout("lighthouse")                                    # units: STUDS on every axis (1 plate = PL = 0.4)
    s.add(cone(r1=5, r2=3.5, h=24).at(0, 12, 0), "white")         # x right, y up, z toward the front
    s.add(cyl(r=5.5, h=4 * PL).at(0, 24.8, 0), "red")
    s.add(prism([(-3, 0), (3, 0), (0, 4)], depth=2).at(0, 26, 0), "red")      # polygon in x-y, extruded along z
    s.add(revolve([(0, 0), (4, 0), (4, 1), (2, 3), (0, 3)]).at(0, 27, 0), "black")  # profile (radius, y)
    s.cut(box(2, 3, 9).at(0, 4, 5))                                # carve a door out of everything
    s.render("concept.png")                                       # smooth concept sheet (4 views)
    s.slices("layers.txt")                                        # per-plate maps to build from
    s.to_clump("/abs/ref.ops.json")                               # brick-resolution reference for SuperBrick

The reference clump goes into its own project (project {action:"open", path:"ref.sb", create:true}, then
edit {ops_file:"/abs/ref.ops.json"}): look shows it from the same views as the model, so proportions and
silhouettes can be compared side by side. Blockout units are studs with z toward the FRONT; to_clump turns
that into SuperBrick grid units (plates up, front = -z).

Shapes are centred on their own origin; chain .at(x, y, z), .rot(R) (a 3x3 rotation matrix),
.scale(k). Combine: a | b (union), a - b (cut), a & b (intersect), smooth(a, b, k). Each s.add() part carries
one colour; the nearest part colours the surface. A photo as reference: trace its outline into prism() points
(x right, y up) and extrude -- the silhouette is then exact.
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from clumps import rgb as colour_rgb  # noqa: E402

# camera directions (azimuth, elevation) in degrees; azimuth 0 looks at the front
VIEWS = {"front": (0, 0), "back": (180, 0), "left": (-90, 0), "right": (90, 0), "top": (0, 90),
         "front-left": (-40, 28), "front-right": (40, 28), "back-left": (-140, 28), "back-right": (140, 28),
         "hero": (-35, 22)}


def _basis(az, el):
    a, e = math.radians(az), math.radians(el)
    c = np.array([math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e)])  # toward camera
    r = np.array([math.cos(a), 0.0, -math.sin(a)])
    return r, np.cross(c, r), c

PL = 0.4      # one plate, in studs
BR = 1.2      # one brick, in studs
LDU = 20.0    # LDU per stud


# --------------------------------------------------------------------------------------------
# signed distance shapes
# --------------------------------------------------------------------------------------------
class Shape:
    def __init__(self, f, lo, hi):
        self.f, self.lo, self.hi = f, np.asarray(lo, float), np.asarray(hi, float)
        self.M = np.eye(3)        # local -> world rotation
        self.t = np.zeros(3)
        self.k = 1.0

    def _copy(self):
        s = Shape(self.f, self.lo, self.hi)
        s.M, s.t, s.k = self.M.copy(), self.t.copy(), self.k
        return s

    def at(self, x, y, z):
        s = self._copy()
        s.t = s.t + np.array([x, y, z], float)
        return s

    def rot(self, R):
        s = self._copy()
        R = np.asarray(R, float)
        s.M, s.t = R @ s.M, R @ s.t
        return s

    def scale(self, k):
        s = self._copy()
        s.k, s.t = s.k * k, s.t * k
        return s

    def sdf(self, p):
        q = ((p - self.t) @ self.M) / self.k
        return self.f(q) * self.k

    def bounds(self):
        c = np.array([[x, y, z] for x in (self.lo[0], self.hi[0]) for y in (self.lo[1], self.hi[1])
                      for z in (self.lo[2], self.hi[2])]) * self.k
        w = c @ self.M.T + self.t
        return w.min(0), w.max(0)

    def __or__(self, o):
        return _combine(lambda a, b: np.minimum(a, b), self, o, "union")

    def __sub__(self, o):
        return _combine(lambda a, b: np.maximum(a, -b), self, o, "cut")

    def __and__(self, o):
        return _combine(lambda a, b: np.maximum(a, b), self, o, "and")


def _combine(op, a: Shape, b: Shape, kind):
    def f(p):
        return op(a.sdf(p), b.sdf(p))
    alo, ahi = a.bounds()
    blo, bhi = b.bounds()
    if kind == "union":
        lo, hi = np.minimum(alo, blo), np.maximum(ahi, bhi)
    elif kind == "and":
        lo, hi = np.maximum(alo, blo), np.minimum(ahi, bhi)
    else:
        lo, hi = alo, ahi
    return Shape(f, lo, hi)


def smooth(a: Shape, b: Shape, k=1.0):
    """Union with a fillet of radius ~k studs (organic blends: necks, shoulders, roots)."""
    def f(p):
        d1, d2 = a.sdf(p), b.sdf(p)
        h = np.clip(0.5 + 0.5 * (d2 - d1) / k, 0, 1)
        return d2 + (d1 - d2) * h - k * h * (1 - h)
    s = a | b
    return Shape(f, s.lo - k, s.hi + k)


def _len(v):
    return np.sqrt((v * v).sum(-1))


def box(sx, sy, sz, r=0.0):
    """Box of full size sx x sy x sz studs (r = edge rounding)."""
    h = np.array([sx, sy, sz], float) / 2

    def f(p):
        q = np.abs(p) - (h - r)
        return _len(np.maximum(q, 0)) + np.minimum(q.max(-1), 0) - r
    return Shape(f, -h, h)


def sphere(r):
    return Shape(lambda p: _len(p) - r, [-r] * 3, [r] * 3)


def ellipsoid(rx, ry, rz):
    rr = np.array([rx, ry, rz], float)

    def f(p):
        k0 = _len(p / rr)
        k1 = _len(p / (rr * rr))
        return k0 * (k0 - 1) / np.maximum(k1, 1e-9)
    return Shape(f, -rr, rr)


def cyl(r, h):
    """Upright cylinder (axis y), radius r, height h, centred."""
    def f(p):
        d = np.stack([np.sqrt(p[:, 0] ** 2 + p[:, 2] ** 2) - r, np.abs(p[:, 1]) - h / 2], 1)
        return np.minimum(d.max(1), 0) + _len(np.maximum(d, 0))
    return Shape(f, [-r, -h / 2, -r], [r, h / 2, r])


def cone(r1, r2, h):
    """Upright truncated cone, bottom radius r1, top radius r2, height h, centred (iq capped cone)."""
    def f(p):
        q = np.stack([np.sqrt(p[:, 0] ** 2 + p[:, 2] ** 2), p[:, 1]], 1)
        hh = h / 2
        k1 = np.array([r2, hh])
        k2 = np.array([r2 - r1, 2 * hh])
        ca = np.stack([q[:, 0] - np.minimum(q[:, 0], np.where(q[:, 1] < 0, r1, r2)), np.abs(q[:, 1]) - hh], 1)
        cb = q - k1 + k2 * np.clip(((k1 - q) @ k2) / (k2 @ k2), 0, 1)[:, None]
        s = np.where((cb[:, 0] < 0) & (ca[:, 1] < 0), -1.0, 1.0)
        return s * np.sqrt(np.minimum((ca * ca).sum(1), (cb * cb).sum(1)))
    r = max(r1, r2)
    return Shape(f, [-r, -h / 2, -r], [r, h / 2, r])


def torus(R, r):
    """Ring lying flat (in x-z), major radius R, tube radius r."""
    def f(p):
        q = np.stack([np.sqrt(p[:, 0] ** 2 + p[:, 2] ** 2) - R, p[:, 1]], 1)
        return _len(q) - r
    return Shape(f, [-R - r, -r, -R - r], [R + r, r, R + r])


def capsule(a, b, r):
    """Rounded rod from point a to point b (studs), radius r -- limbs, beams, branches."""
    a, b = np.asarray(a, float), np.asarray(b, float)

    def f(p):
        pa, ba = p - a, b - a
        h = np.clip((pa @ ba) / (ba @ ba), 0, 1)
        return _len(pa - h[:, None] * ba) - r
    return Shape(f, np.minimum(a, b) - r, np.maximum(a, b) + r)


def _poly2d(px, py, pts):
    pts = np.asarray(pts, float)
    d = (px - pts[0, 0]) ** 2 + (py - pts[0, 1]) ** 2
    s = np.ones_like(px)
    n = len(pts)
    for i in range(n):
        vi, vj = pts[i], pts[i - 1]
        ex, ey = vj[0] - vi[0], vj[1] - vi[1]
        wx, wy = px - vi[0], py - vi[1]
        t = np.clip((wx * ex + wy * ey) / (ex * ex + ey * ey + 1e-12), 0, 1)
        bx, by = wx - ex * t, wy - ey * t
        d = np.minimum(d, bx * bx + by * by)
        c1 = py >= vi[1]
        c2 = py < vj[1]
        c3 = ex * wy > ey * wx
        flip = (c1 & c2 & c3) | (~c1 & ~c2 & ~c3)
        s = np.where(flip, -s, s)
    return s * np.sqrt(d)


def prism(points, depth, plane="xy"):
    """A polygon extruded to a slab. plane 'xy' = drawn as seen from the FRONT (x right, y up), extruded
    along z; 'zy' = drawn as seen from the RIGHT side (z toward the front = right on paper... use (z, y)),
    extruded along x; 'xz' = drawn as seen from ABOVE (x right, z toward the viewer), extruded along y."""
    pts = np.asarray(points, float)
    ax = {"xy": (0, 1, 2), "zy": (2, 1, 0), "xz": (0, 2, 1)}[plane]

    def f(p):
        d2 = _poly2d(p[:, ax[0]], p[:, ax[1]], pts)
        w = np.stack([d2, np.abs(p[:, ax[2]]) - depth / 2], 1)
        return np.minimum(w.max(1), 0) + _len(np.maximum(w, 0))
    lo, hi = np.zeros(3), np.zeros(3)
    lo[ax[0]], hi[ax[0]] = pts[:, 0].min(), pts[:, 0].max()
    lo[ax[1]], hi[ax[1]] = pts[:, 1].min(), pts[:, 1].max()
    lo[ax[2]], hi[ax[2]] = -depth / 2, depth / 2
    return Shape(f, lo, hi)


def revolve(profile):
    """Lathe a (radius, y) profile polygon around the vertical axis -- towers, vases, domes, wheels, bodies."""
    pts = np.asarray(profile, float)

    def f(p):
        r = np.sqrt(p[:, 0] ** 2 + p[:, 2] ** 2)
        return _poly2d(r, p[:, 1], pts)
    R = pts[:, 0].max()
    return Shape(f, [-R, pts[:, 1].min(), -R], [R, pts[:, 1].max(), R])


# --------------------------------------------------------------------------------------------
# the blockout scene
# --------------------------------------------------------------------------------------------
class Blockout:
    def __init__(self, title="blockout"):
        self.title = title
        self.parts: list[tuple[Shape, object, str]] = []
        self.cuts: list[Shape] = []

    def add(self, shape: Shape, color="light bluish gray", label=""):
        self.parts.append((shape, color, label))
        self.__dict__.pop("_bb", None)
        return self

    def cut(self, shape: Shape):
        """Carve `shape` out of every part added SO FAR (parts added later -- wheels in the arches,
        glass in the window holes -- are not cut)."""
        self.cuts.append((shape, len(self.parts)))
        return self

    def mirror_x(self, about=0.0):
        """Duplicate every part mirrored across x = about (build one half, get both)."""
        S = np.diag([-1.0, 1.0, 1.0])
        new = []
        for sh, col, lab in self.parts:
            m = sh._copy()
            f0, M0, t0, k0 = sh.f, sh.M.copy(), sh.t.copy(), sh.k

            def f(p, f0=f0, M0=M0, t0=t0, k0=k0):
                q = p.copy()
                q[:, 0] = 2 * about - q[:, 0]
                return f0(((q - t0) @ M0) / k0) * k0
            lo, hi = sh.bounds()
            lo2, hi2 = lo.copy(), hi.copy()
            lo2[0], hi2[0] = 2 * about - hi[0], 2 * about - lo[0]
            m = Shape(f, lo2, hi2)
            new.append((m, col, lab + " (mirror)"))
        self.parts += new
        return self

    # -- evaluation -------------------------------------------------------------------
    def _eval(self, p):
        # exact distance only near each part's bounding box; elsewhere the box distance (a lower bound,
        # so sphere tracing stays safe) -- keeps scenes with dozens of primitives fast
        if not hasattr(self, "_bb") or len(self._bb) != len(self.parts):
            self._bb = [sh.bounds() for sh, _, _ in self.parts]
        ds = np.empty((len(p), len(self.parts)))
        for k, (sh, _, _) in enumerate(self.parts):
            lo, hi = self._bb[k]
            q = np.maximum(np.maximum(lo - p, p - hi), 0)
            db = _len(q)
            near = db < 0.6
            ds[:, k] = db + 0.3
            if near.any():
                ds[near, k] = sh.sdf(p[near])
        for c, n in self.cuts:
            lo, hi = c.bounds()
            near = (_len(np.maximum(np.maximum(lo - p, p - hi), 0)) < 0.6)
            if near.any():
                ds[near, :n] = np.maximum(ds[near, :n], -c.sdf(p[near])[:, None])
        idx = ds.argmin(1)
        return ds[np.arange(len(p)), idx], idx

    def sdf(self, p):
        return self._eval(p)[0]

    def bounds(self):
        b = [sh.bounds() for sh, _, _ in self.parts]
        return np.min([x[0] for x in b], 0), np.max([x[1] for x in b], 0)

    def rgb(self, i):
        return np.array(colour_rgb(self.parts[i][1]), float)

    # -- concept render (sphere tracing) ----------------------------------------------
    def render_view(self, size=480, az=-35, el=22, view=None, bg=(244, 245, 247), ground=True):
        if view:
            az, el = VIEWS[view]
        r, u, c = _basis(az, el)
        lo, hi = self.bounds()
        ctr = (lo + hi) / 2
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        pr = (corners - ctr) @ np.stack([r, u]).T
        ext = np.maximum(pr.max(0) - pr.min(0), 1e-6)
        scale = size * 0.86 / ext.max()
        pc = (pr.max(0) + pr.min(0)) / 2
        span = float(np.linalg.norm(hi - lo)) + 1e-6
        ii, jj = np.meshgrid(np.arange(size), np.arange(size))
        sx = (ii.ravel() + 0.5 - size / 2) / scale + pc[0]
        sy = -(jj.ravel() + 0.5 - size / 2) / scale + pc[1]
        o = ctr + sx[:, None] * r + sy[:, None] * u + c * span
        d = np.tile(-c, (len(o), 1))
        t = np.zeros(len(o))
        hit = np.zeros(len(o), bool)
        alive = np.ones(len(o), bool)
        tmax = 2 * span
        eps = span * 1e-3
        for _ in range(160):
            a = np.nonzero(alive)[0]
            if len(a) == 0:
                break
            dist = self.sdf(o[a] + t[a, None] * d[a])
            h = dist < eps
            hit[a[h]] = True
            t[a] += np.maximum(dist * 0.8, eps * 0.5)
            dead = h | (t[a] > tmax)
            alive[a[dead]] = False
        img = np.tile(np.array(bg, float), (len(o), 1))
        key = np.array([-0.55, 0.8, 0.45]); key /= np.linalg.norm(key)
        fill = np.array([0.7, 0.35, 0.6]); fill /= np.linalg.norm(fill)
        if hit.any():
            hi_ = np.nonzero(hit)[0]
            p = o[hi_] + t[hi_, None] * d[hi_]
            _, idx = self._eval(p)
            e = eps * 2
            n = np.stack([self.sdf(p + e * np.eye(3)[k]) - self.sdf(p - e * np.eye(3)[k]) for k in range(3)], 1)
            n /= np.maximum(_len(n)[:, None], 1e-9)
            sh = self._soft_shadow(p + n * eps * 4, key, span)
            occ = self._ao(p, n, span)
            cols = np.stack([self.rgb(i) for i in range(len(self.parts))])[idx]
            lam = np.clip(n @ key, 0, 1) * (0.35 + 0.65 * sh)
            light = (0.30 + 0.62 * lam + 0.16 * np.clip(n @ fill, 0, 1) + 0.12 * (0.5 + 0.5 * n[:, 1])) * occ
            hk = key + c; hk /= np.linalg.norm(hk)
            spec = np.clip(n @ hk, 0, 1) ** 30 * sh
            img[hi_] = np.clip(cols * light[:, None] + 255 * 0.18 * spec[:, None], 0, 255)
        if ground and abs(c[1]) > 1e-3 and el > 2:
            miss = np.nonzero(~hit)[0]
            gy = lo[1]
            tg = (gy - o[miss, 1]) / d[miss, 1]
            ok = tg > 0
            gp = o[miss[ok]] + tg[ok, None] * d[miss[ok]]
            sh = self._soft_shadow(gp + np.array([0, eps * 4, 0]), key, span)
            img[miss[ok]] = np.array(bg, float) * (0.80 + 0.20 * sh)[:, None]
        im = Image.fromarray(img.reshape(size, size, 3).astype(np.uint8))
        im.info["cam"] = dict(r=r, u=u, scale=scale, pc=pc, ctr=ctr)
        return im

    def _soft_shadow(self, p, L, span, k=10.0):
        res = np.ones(len(p))
        t = np.full(len(p), span * 0.01)
        for _ in range(48):
            h = self.sdf(p + t[:, None] * L)
            res = np.minimum(res, np.clip(k * h / t, 0, 1))
            t += np.clip(h, span * 0.005, span * 0.1)
        return np.clip(res, 0, 1)

    def _ao(self, p, n, span):
        occ = np.zeros(len(p))
        w = 1.0
        for i in range(1, 6):
            hstep = span * 0.012 * i
            occ += w * np.clip(hstep - self.sdf(p + n * hstep), 0, None) / hstep
            w *= 0.6
        return np.clip(1 - 0.35 * occ, 0.4, 1)

    def render(self, out, views=("hero", "front", "right", "top"), size=420):
        tiles = []
        for v in views:
            im = self.render_view(size=size, view=v) if isinstance(v, str) else self.render_view(size, az=v[0], el=v[1])
            ImageDraw.Draw(im).text((8, 6), str(v), fill=(110, 110, 110))
            tiles.append(im)
        _tile(tiles, out, size)
        lo, hi = self.bounds()
        ext = hi - lo
        print(f"concept -> {out}   size {ext[0]:.1f} x {ext[2]:.1f} studs footprint, {ext[1]:.1f} studs "
              f"= {ext[1] / PL:.0f} plates tall")
        return out

    # -- brick-resolution voxels ------------------------------------------------------
    def voxels(self, xs=1.0, ys=PL, zs=1.0, ss=3, thresh=0.5):
        """Occupancy at brick resolution (default 1 stud x 1 plate x 1 stud, supersampled ss^3).
        Returns (occ[nx, ny, nz] bool, color index[nx, ny, nz], origin (studs))."""
        lo, hi = self.bounds()
        lo = np.floor(lo / [xs, ys, zs]) * [xs, ys, zs]
        n = np.ceil((hi - lo) / [xs, ys, zs]).astype(int)
        nx, ny, nz = n
        offs = (np.arange(ss) + 0.5) / ss
        frac = np.zeros((nx, ny, nz))
        votes = np.zeros((nx, ny, nz, len(self.parts)))
        gx, gy, gz = np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
        for ox in offs:
            for oy in offs:
                for oz in offs:
                    p = np.stack([(gx + ox) * xs, (gy + oy) * ys, (gz + oz) * zs], -1).reshape(-1, 3) + lo
                    d, idx = self._eval(p)
                    inside = (d < 0).reshape(n)
                    frac += inside
                    np.add.at(votes.reshape(-1, len(self.parts)), (np.arange(len(p))[inside.ravel()], idx[inside.ravel()]), 1)
        occ = frac / ss ** 3 >= thresh
        col = votes.argmax(-1)
        return occ, col, lo, (xs, ys, zs)

    def to_clump(self, path=None, hollow=2, at=None, label=None, thresh=0.5):
        """The blockout at brick resolution (1 stud x 1 plate cells) filled with bricks and plates (a hollow
        shell `hollow` studs thick) as a clumps.Clump; saved as an ops file when `path` is given. It is a
        REFERENCE for its own project, not part of the model. at = grid corner (x, y plates, z) of its box;
        by default the blockout's own coordinates (front = -z in grid units)."""
        from sculpt import fill
        occ, col, lo, step = self.voxels(thresh=thresh)
        names = [c if isinstance(c, str) else "light bluish gray" for _, c, _ in self.parts]
        palette = list(dict.fromkeys(names))
        idx = np.array([palette.index(n) for n in names])[col]
        occ, idx = occ[:, :, ::-1], idx[:, :, ::-1]            # blockout z points to the front, grid z back
        corner = at or (int(round(lo[0])), int(round(lo[1] / PL)), int(round(-(lo[2] + occ.shape[2]))))
        c = fill(occ, idx, palette, hollow=hollow, at=corner, title=label or f"{self.title} reference",
                 step_per_layer=False)
        print(f"{self.title}: {occ.sum()} cells -> {len(c)} parts")
        if path:
            c.save(path)
        return c

    def slices(self, out=None, every=1, **kw):
        """Layer maps from the bottom up, rows back->front, columns left->right; one letter per colour."""
        occ, col, lo, step = self.voxels(**kw)
        letters = {}
        for i, (_, c, _) in enumerate(self.parts):
            key = str(c)
            if key not in letters.values():
                pass
        names = [str(c) for _, c, _ in self.parts]
        uniq = list(dict.fromkeys(names))
        sym = {n: "ABCDEFGHJKLMNPQRSTUVWXYZ"[k] if k < 24 else "#" for k, n in enumerate(uniq)}
        lines = [f"{self.title}: {occ.shape[0]} x {occ.shape[2]} studs, {occ.shape[1]} layers of {step[1]} studs",
                 "legend: " + ", ".join(f"{v}={k}" for k, v in sym.items()) + ", .=empty",
                 f"origin (left, bottom, back) = ({lo[0]:g}, {lo[1]:g}, {lo[2]:g}) studs; rows run back -> front"]
        for y in range(0, occ.shape[1], every):
            lines.append(f"\nlayer {y} (y = {lo[1] + y * step[1]:.1f} studs = {y * step[1] / PL:.0f} plates up)")
            for z in range(occ.shape[2]):
                row = "".join(sym[names[col[x, y, z]]] if occ[x, y, z] else "." for x in range(occ.shape[0]))
                lines.append("  " + row)
        txt = "\n".join(lines) + "\n"
        if out:
            Path(out).write_text(txt)
            print(f"slices -> {out}")
        return txt


def _tile(tiles, out, size):
    cols = 2 if len(tiles) == 4 else min(3, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * size, rows * size), (255, 255, 255))
    for i, im in enumerate(tiles):
        sheet.paste(im, ((i % cols) * size, (i // cols) * size))
    sheet.save(out)


if __name__ == "__main__":
    print(__doc__)
