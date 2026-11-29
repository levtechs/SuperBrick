# Tool reference

## SuperBrick

Use the `superbrick` MCP server's tools (`mcp__superbrick__edit` in Claude Code, `superbrick_edit` in opencode; `where`, `select`, `look`, `search`, `verify`, `project`, `publish`).

- **rotate on a joint:** parts sitting on a turntable, hinge or ball turn about that joint when you leave out `pivot`; a pivot off its axis is refused, and so is a turn that leaves the parts held by nothing. Use `hinge {part, angle}` for a single hinged part.
Their replies carry the picture inline, so there's no image file to Read.
- If they show as deferred tools, load all eight in one ToolSearch call.
- Open the project first with `project {"action":"open","path":P,"create":true}`. Every tool takes `as`, your
  agent name for that call (default: the server's `--user`); pass it on every call only when you need a
  name of your own. Sub-agents calling through your MCP server share yours; a helper in another process (a
  second server, the CLI) needs its own. Never `human`.
- One project per agent: a second `open` (or a `project` argument pointing elsewhere) is refused. Build
  other pieces as sub-builds in the same project. An import by an agent arrives as one draft.
- Pass `"project": P` (an absolute path) on every call.

The CLI takes the same JSON. Use it from scripts only (a long batch kept in a file, a nightly check); in a
conversation, use the MCP tools.

```
sb --new NAME --user claude [--import model.ldr]   # makes NAME.sb; the import arrives as your draft
sb P.sb --user NAME TOOL 'JSON'             # one call; [--out DIR] [--no-images]
sb P.sb --user NAME --ops @calls.json       # [{"tool":"edit","args":{...}}, {"tool":"verify","args":{}}]
sb P.sb --user NAME export -o out.ldr       # your view: the model plus your drafts (no --user: accepted only)
sb mcp --user NAME [P.sb]                   # the MCP server (set up in .mcp.json as "superbrick")
sb tools [TOOL]                             # the tools, or one tool's full schema
```

Each call prints a JSON reply: `ok`, `tool`, `text`, `data` (ids, sets, numbers), and `images` (a list of
`{path, caption, width, height}`). A failed call exits with code 1 and `"ok": false`. The pictures go to
`$TMPDIR/sb-out/<stem>/` unless you pass `--out`, and only the newest 40 are kept. Coordinates are LDU with
y down, unless you pass `units:"grid"` (studs and plates, y up, z not flipped). `ids` takes numbers,
`"last"`, a selection id (`"s2"`) or a selection name (a `group` name works too), wherever it appears.
Colours are LDraw numbers or names. Unknown arguments, and a non-boolean for a true/false flag, are refused
with the list of valid ones. Inside one `edit` batch, `"last"` means what the earlier ops of that batch
made or changed.

| Tool | Main arguments | Notes |
|---|---|---|
| `edit` | `ops` or `ops_file`, `label`, `step`, `dry_run`, `units`, `images` | ops: `add {part,color,at,rot,anchor?}` / `{parts:[…]}` / `{ldraw}` (`anchor:"corner"` places by the low corner of the turned body box; `drop_clashes:true` leaves out parts that would clash; `free:true` skips the check); `pattern {part\|parts\|ldraw, at, along:[{by,count}…], bond?, colors?, colors_by?, seed?, skip?}`; `fill {part, from, to, rot?, bond?, ends?, colors?, skip?}`; `place {from:"cN",pick}`; `move {ids,by\|to}`; `rotate {ids,axis,angle,pivot}`; `mirror`; `copy {ids,by,count}`; `remove`; `paint`; `connect {source:{part,index},target:{part,index},pose?}` (the source part and everything joined to it moves; indexes from `project inspect`); `hinge {part,angle,at?}` (turns the side holding `part`; a complete hinge such as 1927 at `at` is split into its two halves first); `split {ids}`; `group`/`subbuild {ids,name}`; `hide`/`lock`; `step {label}`; `restep {ids,after}`. add/place/pattern/fill take `after:id` (join that part's step). `step:true` on the edit ends a construction step after it. The batch is all or nothing and is checked once, after its last op. |
| `where` | `part` or `ids`, `near` or `near_ids`, `radius` (60), `limit` (6, max 24), `rot`, `facing`, `connectors` | Saves set `cN`, nearest first; one picture panel per seat. Every candidate has passed the checker. Without `connectors:true` it tries only stud seats in the given `rot`. With `ids`, every part of the group is tried as the one that connects. |
| `select` | `ids`, `box`, `near`, `color`, `part`, `connected` (studs/rigid/touching), `add`/`and`/`minus`, `name` | Gives `sN`. The `name` then works as `ids` in every tool. `connected:"studs"` follows every connection the checker proves (clips, pins and hinges too). |
| `look` | `views` (≤4; names or `[yaw,pitch]`), `ids`, `isolate` (bool), `hide`, `dim`, `badges`, `size`, `compare {page, box?, view?}` | With `ids`, the rest is dimmed. Badges show by default up to 40 parts. `compare` puts a picture (a photo, a concept image, a booklet page) beside the render from one camera. |
| `search` | `query` or `similar`, `color`, `limit`; `elements` (LEGO element IDs); `set` (a set number or name) | Thumbnails with sizes in studs and plates. It gives the current part number (3023b for a 1x2 plate). `elements` maps the 7-digit IDs from a booklet's parts list to part + colour; `set` lists a set's whole inventory as LDraw parts and colours (`data.booklet_inventory`). |
| `verify` | `ids`, `between {a,b}`, `weakest`, `views` | The checker's report: `RESULT: LEGAL (verified)` / `UNVERIFIED` / `ILLEGAL`, groups, link types; COLLISION and CONFLICT lettered A…, FLOATING groups F1…, then LOOSE / UNVERIFIED / UNCHECKED warnings. `data` has the counts and ids. |
| `project` | `action`: `open {path,create,import,as}`, `info`, `parts {ids,limit}`, `inspect {part\|id}`, `drafts`, `withdraw {ids}`, `log`, `export {path}`, `selections`, `colours`, `inventory {steps?,against?}`, `checkpoint`, `restore`… | `export` writes your view (drafts too), in step order. `inventory` counts by part and colour (`steps:"1-8"` for some steps only), and with `against` (a set number, a JSON path or a list) lists missing, extra and wrong-colour pieces. |
| `publish` | `kind` (instructions/studio), `size` (128–1600), `high_quality`, `plan_only`, `job`, `wait` | A background job on the model you see (your drafts included). `wait` (seconds) returns as soon as the job ends; `job` collects one started earlier. |

**Statuses.** COLLISION (solid overlap: refuses the edit), CONFLICT (a connection that cannot be: a stud
not pressed home, a clip on the wrong bar size), FLOATING (connected to nothing), LOOSE (not connected to
the model built so far at its step: held only by later parts, or a separate group), UNVERIFIED / UNCHECKED
(no connector data, collision-checked only), OK. Link types: stud, side-stud, tube, pin-hole,
axle-axlehole, clip-bar, bar, hinge, ball, gen (generic).

Things that bite:
- A zero `move` still makes an empty draft.
- `units` belongs to the edit, not to an op.
- In zsh, `SB="sb P.sb --user claude"; $SB edit …` fails, because the variable is not split into words.
  Write the command out.
- After reinstalling SuperBrick, a running `sb mcp` restarts itself on its next call, keeping the open
  projects.

## Generators (scripts/)

All generators work in **grid units**: x studs right, y plates up, z studs toward the back (the model's
front is −z). They add parts to a `clumps.Clump` and save it as an ops file; the clump goes in with
`edit {ops_file:"/abs/…json"}` (label and steps come from the file unless the call overrides them).

### clumps.py

- `Clump(label)`; `.put(part, colour, at, rot=None, optional=False)` with `at` the low corner (least x,
  bottom, least z) of the part's turned body box, studs left out. `optional=True` parts go in with
  `drop_clashes`.
- `.step(label)` starts a new construction step inside the batch; `.save(path)` writes the ops file;
  `.batch()` returns the edit arguments; `len(c)` counts parts.
- `facing(dx, dz)`: the rotation that turns a part's front (an unturned slope, window or face points to
  −z) toward `(dx, dz)`. `TURN = facing(1, 0)`: a quarter turn, so plates and bricks run long along z.
- `rgb(colour)`: an approximate colour for previews.

### blockout.py: the 3D concept reference

- **Primitives** (in studs; `PL` = 0.4 is one plate, `BR` = 1.2 is one brick): `box(sx,sy,sz,r)`,
  `sphere(r)`, `ellipsoid(rx,ry,rz)` (takes radii), `cyl(r,h)`, `cone(r1,r2,h)`, `torus(R,r)`,
  `capsule(a,b,r)`, `prism(points, depth, plane)`, `revolve(profile)`, `smooth(a,b,k)`.
- **Combining.** Shapes chain `.at(x,y,z) .rot(R) .scale(k)` and combine with `|`, `-` and `&`.
- **Blockout** (z toward the FRONT inside the blockout; `to_clump` converts):
  - `Blockout(title)`, `.add(shape, colour, label)`.
  - `.cut(shape)` carves only the parts added before it.
  - `.mirror_x()`.
  - `.render(out)`: a concept sheet (hero, front, right, top), about 10 s.
  - `.slices(out)`: ASCII layer maps. `.voxels()`: occupancy and colour at 1 stud × 1 plate.
  - `.to_clump(path, hollow=2, at=None)`: the blockout filled with bricks and plates as a reference clump.
    It goes into its own project (`ref.sb`), never into the model.

### dome.py: smooth curved masses

- `field(nx, nz, fn)` builds a height field in plates (`nan` means no cell).
- `band(m, H, levels, j, origin=(ox,oz), colour=fn, fill="dark brown", hollow=2, skip=set())` adds band
  `j` (`levels[j]`..`levels[j+1]`) to Clump `m`, which contains:
  - a hollow core: fill parts kept near the surface;
  - the slope skin: runs of terrace cells covered by the slope whose run fits (cheese for 1, curved 2x1,
    3x1, 4x1);
  - painted fill faces where no slope covers.
- `colour(x, z, y, kind)` gets the world cell, and `kind` is `slope`, `tile` or `fill`. Use it to draw the
  subject's pattern across the curve. A good way is to unwrap the surface to (arc length, height), draw
  seams there as polylines, and colour by distance to the nearest seam.
- `skip` is a set of world voxels left empty for hand-built parts (side-stud carriers, a neck root, a
  window). No skin piece is placed over a skipped cell.
- Use rise-2 bands on steep sides and rise-3 bands where the curve flattens. One band (or a few) per clump.
- **Limits:**
  - It only builds **upper** surfaces: the shape narrows as it rises.
  - If the height drops by more than one band from one stud to the next, there is no slope that fits, so
    the step shows as a vertical painted wall. Make the field gentler there (wider footprint, or more bands),
    or cover the wall by hand.
  - Cells lower than `levels[0] - 0.5` are dropped without warning. Start `levels` at the base of the shape.
- **Lower half of a round form** (sphere, helmet bowl, belly), which dome.py cannot do: corbel the core
  outward plate by plate, and skin the underside with inverted curved slopes (24201 2x1, 13547 4x1,
  32803 2x2, 3665a 1x2 inverted). Or hide the underside: on a stand, a collar or a base nobody sees it.
  Straight vertical sides under a dome read as a barrel. Pull them in toward the bottom with inverted
  slopes even when that is only one band.

### sculpt.py and terrain.py

- `sculpt.fill(occ[x,y,z], col, palette, hollow, bricks=True, at, model)` covers voxels greedily with
  bricks and plates, alternating direction per layer, preferring supported and seam-bridging parts, and adds
  them to Clump `model`. `shell(occ, k)` hollows the fill; `heightmap(occ)` gives the top surface.
  For a plain box, `edit {op:"fill"}` is simpler.
- `terrain.cliff(H, plateau, top, falloff, noise_amp)`, `strata(rng, bands)` (colour by height band),
  `build(m, H, at, side, top, hollow, caps, density, cheese)`. Rocky islands and cliffs, capped with slopes
  (the caps are optional parts: those that would clash are dropped). Beware: per-cell random heights look
  like gravel. Shape the terrain in big planes and use noise only for accents.
