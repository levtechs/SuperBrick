"""Clumps: generated structure (noise terrain, sculpted fills, domes) written as a SuperBrick edit batch.

A generator never builds a model of its own: it writes the parts of ONE clump to an ops file, and the
clump goes into the project through the edit tool, where it is checked and shown like any other edit:

    import sys; sys.path.insert(0, "skills/lego-design/scripts")
    from clumps import Clump, facing, TURN

    c = Clump("rock base")
    c.put("3001", "dark bluish gray", (0, 0, 0))              # grid units: x, z studs; y plates UP
    c.put("3040b", "dark tan", (0, 3, 0), facing(0, -1))       # slope facing the front (-z)
    c.save("/abs/path/rock.ops.json")
    # then: edit {ops_file: "/abs/path/rock.ops.json"}         (optionally with label, step, images)

Frame: SuperBrick grid units -- x right, y plates up, z toward the BACK (the front of a model is -z,
as in LDraw). Every position is the LOW CORNER of the part's turned body box (least x, bottom, least z;
studs left out), which is what edit's anchor:"corner" takes: a 2x4 brick at (0, 0, 0) covers studs
x 0..4, z 0..2 and plates 0..3, whichever way it is turned.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

ROW_ORDER_IDENTITY = None   # an unturned part


def facing(dx: float, dz: float) -> list[float]:
    """Rotation (9 numbers, LDraw row order) that turns a part's FRONT -- the way an unturned slope,
    window or face points: LDraw -z -- to face direction (dx, dz) in grid units."""
    n = math.hypot(dx, dz) or 1.0
    s, c = -dx / n, -dz / n
    r = [c, 0.0, s, 0.0, 1.0, 0.0, -s, 0.0, c]
    return [round(v, 9) + 0.0 for v in r]


TURN = facing(1, 0)   # a quarter turn about the vertical: plates and bricks then run long along z


class Clump:
    """Parts for one edit batch. `put` adds a part at a grid corner; `step` ends an instruction step;
    `optional=True` parts are left out by SuperBrick when they would clash with the model
    (edit's drop_clashes), e.g. decorative caps over hand-built details."""

    def __init__(self, label: str = ""):
        self.label = label
        self.ops: list[dict] = []
        self._open: dict | None = None
        self.count = 0

    def put(self, part: str, colour, at, rot=None, optional: bool = False):
        if self._open is None or bool(self._open.get("drop_clashes")) != optional:
            self._open = {"op": "add", "anchor": "corner", "parts": []}
            if optional:
                self._open["drop_clashes"] = True
            self.ops.append(self._open)
        p = {"part": str(part), "color": colour, "at": [_num(v) for v in at]}
        if rot is not None:
            p["rot"] = [float(v) for v in rot]
        self._open["parts"].append(p)
        self.count += 1
        return self

    def step(self, label: str = ""):
        """End an instruction step here (an edit `step` op)."""
        if self.ops and self.ops[-1].get("op") != "step":
            self.ops.append({"op": "step", **({"label": label} if label else {})})
        self._open = None
        return self

    def batch(self) -> dict:
        ops = self.ops[:-1] if self.ops and self.ops[-1].get("op") == "step" else self.ops
        out = {"units": "grid", "ops": ops}
        if self.label:
            out["label"] = self.label
        return out

    def save(self, path) -> str:
        """Write the ops file; pass its absolute path to edit as ops_file."""
        path = Path(path).expanduser().resolve()
        path.write_text(json.dumps(self.batch()))
        print(f"{self.label or 'clump'}: {self.count} parts in {len(self.ops)} ops -> {path}")
        return str(path)

    def __len__(self):
        return self.count


def _num(v):
    f = float(v)
    return int(f) if f.is_integer() else f


# Approximate RGB of common LDraw colours, for previews drawn by scripts (SuperBrick knows them all).
RGB = {
    "black": (27, 42, 52), "white": (244, 244, 244), "red": (201, 26, 9), "blue": (0, 85, 191),
    "yellow": (242, 205, 55), "green": (35, 120, 65), "bright green": (75, 159, 74), "orange": (254, 138, 24),
    "tan": (228, 205, 158), "dark tan": (149, 138, 115), "brown": (88, 57, 39), "reddish brown": (88, 42, 18),
    "dark brown": (53, 33, 0), "light bluish gray": (160, 165, 169), "dark bluish gray": (108, 110, 104),
    "light gray": (155, 161, 157), "dark gray": (99, 95, 82), "sand green": (160, 188, 172),
    "dark green": (24, 70, 50), "olive green": (155, 154, 90), "lime": (187, 233, 11),
    "medium azure": (54, 174, 191), "dark azure": (7, 139, 201), "medium blue": (90, 147, 219),
    "dark blue": (10, 52, 99), "sand blue": (96, 116, 161), "light aqua": (173, 195, 192),
    "dark red": (114, 14, 15), "dark orange": (169, 85, 0), "bright light orange": (248, 187, 61),
    "bright light yellow": (255, 240, 58), "nougat": (208, 145, 104), "medium nougat": (170, 125, 85),
    "light nougat": (246, 215, 179), "dark pink": (200, 112, 160), "bright pink": (228, 173, 200),
    "magenta": (146, 57, 120), "medium lavender": (172, 120, 186), "lavender": (225, 213, 237),
    "dark purple": (63, 54, 145), "pearl gold": (170, 127, 46), "flat silver": (137, 135, 136),
    "trans clear": (252, 252, 252), "trans light blue": (174, 233, 239), "trans dark blue": (0, 32, 160),
    "trans red": (201, 26, 9), "trans orange": (240, 143, 28), "trans yellow": (245, 205, 47),
    "trans green": (132, 182, 141), "coral": (255, 105, 143), "warm gold": (189, 151, 79),
}


def rgb(colour) -> tuple:
    """RGB for a colour name (or an RGB tuple, returned as is); unknown names come out mid grey."""
    if isinstance(colour, (tuple, list)):
        return tuple(colour)
    key = str(colour).lower().replace("_", " ").replace("grey", "gray").strip()
    return RGB.get(key, (150, 150, 150))
