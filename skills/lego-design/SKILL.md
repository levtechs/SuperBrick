---
name: lego-design
description: Design original LEGO models that look as good as professionally designed sets, of any subject, shape, size and piece count, as a legal model built and checked in SuperBrick. The input can be a text prompt, a photo of a real (non-LEGO) object, an AI-generated concept image of a possible set, or an existing set to modify. The agent is the designer: it writes a brief, makes a 3D reference when none is given, plans techniques, builds clump by clump with render-and-critique rounds, and optionally makes visual instructions. Use when asked to design, create, invent, MOC, sculpt or "make a LEGO version of" something, or to redesign or modify an existing set.
---

# Designing LEGO models like a professional set designer

You are the designer. The goal is not a pile of legal parts shaped roughly like the subject. It is a model a
fan would mistake for an official set or a top MOC: recognisable at a glance, rich in texture, clever in
technique, solid, and with something happening in it. This takes taste, and taste here means a habit of
making decisions and looking hard at the result. The process below is how to get there.

Nothing here limits you to particular techniques. It tells you which plain solutions to avoid and how to
find better ones. Invent freely, as long as SuperBrick's checker calls the result legal.

**The short version of what makes a set look professional** (read
[references/design-principles.md](references/design-principles.md) once per design; it has the evidence
from real sets):
1. **It reads in one glance.** 2–3 signature features carry the subject; protect them, approximate the rest.
2. **Busy against calm.** Detail is clustered where the eye lands, with quiet fields between.
3. **Materials read as materials.** Each material has its own part vocabulary and joint pattern, not just
   its own colour.
4. **Nothing is flat.** Every face has 2–3 depth planes: recessed, base and proud.
5. **Rhythm, then a break.** Repetition with deliberate exceptions, and seams that never form a grid.
6. **Curves by technique, not by stairs.** Choose a construction direction per face (studs up, studs out,
   hinged, clipped).
7. **A limited palette with one accent**, split roughly 70/20/10.
8. **A moment, not an object.** Story and life in every view.
9. **Framed like art.** A base or stand that echoes the subject; the model breaks its edge.
10. **The double take.** A few parts used so cleverly they look custom-made (NPU, nice part usage).
11. **Legal, solid, finished.** No stray studs, no gaps, nothing hanging by one plate.

## Setup

Everything happens in **SuperBrick** (`sb`: `/Applications/SuperBrick.app/Contents/MacOS/sb` from the
release DMG, `~/.local/bin/sb` when built from source), a LEGO CAD with agent tools. Each design
is one project file, `NAME.sb` (SQLite, with version history). It has eight tools: `edit`, `where`,
`select`, `look`, `search`, `verify`, `project` and `publish`. Every reply is text plus pictures, and the
pictures are the point. Read them.
- **Use the tools of the `superbrick` MCP server.** Their names depend on the agent: `mcp__superbrick__edit`
  in Claude Code, `superbrick_edit` in opencode, and so on. This skill calls them by their short names
  (`edit`, `where`…).
  - Every reply has its picture inline, so there's no file to Read.
  - If you don't have them, the project's MCP config is missing the server (`.mcp.json` for Claude Code,
    `opencode.json` for opencode; the command is `sb mcp --user <your agent name>`, and
    https://github.com/levtechs/SuperBrick/blob/main/docs/AGENTS.md shows the config). Say so; don't fall
    back to the CLI for a whole design.
  - If you only reach them through a code tool (opencode's `execute` / "Code Mode"), the server entry needs
    `"codemode": false`; ask for it. Through code you can't see the argument schemas and the pictures are
    easily lost.
  - In Claude Code, if they show as deferred tools, load all eight in one ToolSearch call:
    `select:mcp__superbrick__edit,mcp__superbrick__where,mcp__superbrick__look,mcp__superbrick__search,mcp__superbrick__select,mcp__superbrick__verify,mcp__superbrick__project,mcp__superbrick__publish`.
  - Call `project {action:"open", path, create?, import?, as?}` first, and pass `"project": P` (the absolute
    path of the `.sb`) on every call.
  - **One project per run.** Everything you build goes into that one `.sb`. The server refuses a second
    project for the same agent: figures, vehicles and other pieces are sub-builds inside it (see "Sub-builds"
    under step 4). Never export, edit the LDraw in a script and import it into a new project.
  - Keep pictures on while building: the picture after each edit is how you catch a wrong part, side or
    height. `"images": false` is for scripted batches you check with `look` straight after.
- **The `sb` CLI is for scripts only:** `sb P.sb --user NAME TOOL 'JSON'` takes the same JSON.
  - Pictures go to `--out DIR`, and only the newest 40 are kept. The reply prints their paths.
  - `--ops @file.json` runs a list of `{"tool":…, "args":{…}}` calls.
  - `sb tools TOOL` prints a tool's full schema.
- **Who you are: your own agent name.** Every change is made as a named agent user, and the name is yours:
  `claude`, `codex`, `opencode` or whatever agent is running this skill. Each name has its own stack of
  drafts, and sees the accepted model plus its own drafts only.
  - **Separate sessions get separate names.** When several agent sessions work at the same time, on
    different projects or on different sub-builds of one model, each needs its own name, such as
    `claude-roof`, passed as `"as":"claude-roof"` on **every** call (the default is the `--user` the server
    was started with); on the CLI, `--user claude-roof`. They never block each other; a piece from another
    name joins your view once the person accepts it.
  - **Your own sub-agents share your name** (leave `as` out), so their pieces land in your drafts where you
    can see and attach them, but only if they call through **the same `superbrick` MCP server** as you
    (sub-agents your harness starts inside your session do). Two processes under one name (a second
    `sb mcp`, the CLI, a separately launched agent) can each propose a draft without seeing the other's;
    give such a helper its own name instead.
  - **Never act as `human`**: that name edits the shared model directly, is reserved for the person, and
    only works from their own terminal.
- **Drafts:** your edits are drafts stacked on the main model, and you see the main model plus your own
  drafts. A human may accept or reject them in the SuperBrick window, and rejection notes come back in later
  replies. In a solo design run nobody accepts anything, and that is fine. `project {action:"export", path}`
  and `sb P.sb --user NAME export -o F` write the model *with* your drafts, and `publish` works on that same
  view.
- **Units and poses:** LDraw units with y pointing down, by default. 1 stud = 20 LDU, 1 plate = 8, 1 brick = 24.
  `at` is the part's LDraw origin, which for bricks and plates is the middle of the top face (studs excluded).
  `units:"grid"` gives x and z in studs and y in plates, with y up. Grid z is *not* flipped: +z points to the
  back, and the `front` view looks from −z. Rotations are 9 numbers in LDraw row order, or shorthands such as
  `"yaw90"` and `"pitch-90*yaw180"`. `anchor:"corner"` on an `add` places a part by the low corner of its
  turned body box (least x, bottom, least z) instead of its origin.
- **Names:** part ids (`#12`) are stable. `"last"` is what your previous edit made. `select … name:"leg-fr"`
  names a set of parts, and the name works anywhere ids do.
- **Speed:** an edit with its check and picture takes about 0.2–0.9 s even on a 650-part model, `where`
  about 1 s, so look often. The first check of a big project after opening it takes a few seconds.

**The checker.** Every edit, `where` candidate and `verify` goes through SuperBrick's connection checker.
It understands studs, side studs, tubes, clips on bars, bars in holes, pins, axles, hinges, ball joints and
turntables, so a legal mate is never called a collision. Each part gets a status:
- **COLLISION** (solid overlap) — the edit is refused.
- **CONFLICT** (an impossible connection, such as a stud not pressed home) and **FLOATING** (connected to
  nothing) — the edit goes in with a warning; fix them.
- **LOOSE** — not held by anything built before it at its step: held only by a later part, or a separate
  group. Fine while designing; it matters for instructions.
- **UNVERIFIED / UNCHECKED** — the part has no connector data (tyres, some flexible parts); it is judged by
  collisions only.
- **OK** otherwise. The verdict is `LEGAL (verified)`, `UNVERIFIED` or `ILLEGAL`. The goal is
  **LEGAL (verified)** in **one group**.

This skill's Python helpers are in `scripts/` next to this file (`K=<this skill's folder>/scripts`). They never build a model of
their own: each writes the parts of ONE clump to an ops file, which goes into the project with
`edit {ops_file}` and is checked and pictured like any other edit (step 4).

| Tool | Use it for |
|---|---|
| `edit` | **The main loop.** One batch per clump: `add`, `pattern` and `fill` for repetition, `place` from `where`, `move`/`rotate`/`mirror`/`copy`/`paint`/`remove`, `connect` and `hinge` for joints. |
| `where` | Legal seats for a part or a clump, nearest first, as a candidate set `cN` with one numbered ghost per panel. |
| `verify` | The checker's full report with errors in red; `weakest` and `between` for structural strength. |
| `look` | Critique views, focus on a clump, `compare` with a reference picture. |
| `search`, `project inspect` | Find parts by shape words; a part's real box, origin and connectors. |
| `publish` | `studio`: a path-traced box-art render. `instructions`: a planned LEGO-style booklet (PDF and pages). |
| `blockout.py` | A 3D concept reference from smooth primitives: a concept render, layer slices, and a brick-resolution reference clump for its own project. |
| `dome.py` | Smooth curved masses (shells, domes, hoods, hills, helmets): studs-up bands skinned with curved slopes, painted by a colour function. |
| `sculpt.py` / `terrain.py` | Greedy brick/plate fill of a voxel mass (hidden cores, hollowing) and rocky terrain or cliffs from a height field. |
| `clumps.py` | The layer under the generators: `Clump.put(part, colour, at, rot)` in grid corner coordinates, `facing(dx, dz)`, `save(ops_file)`. Use it for your own generators. |

Find parts by shape words with `search {query:"slope curved 2x2"}`, which returns a thumbnail grid with
sizes. Check a part's real size, origin and connectors with `project {action:"inspect", part:"87087"}`
**before** designing around it. The reply lists the box, each stud, anti-stud, clip and hole with its
position and axis, and a labelled picture. Part names lie about orientation and origin.
[references/parts-and-techniques.md](references/parts-and-techniques.md) catalogues parts and techniques
that were verified.

## The process

Keep a design folder `runs/design/<name>/` with `NOTES.md` (brief, decisions, critique log), the project
`<name>.sb`, `ops/*.json` (each clump's edit batch, so it can be rerun or redone), `gen/*.py` (generators for
big masses) and `out/` (exports and renders). Update NOTES as you go. It is your memory between rounds and it
is what makes the reasoning visible. Log each clump's name, ids and draft number there; you need them to
redo a clump.

### 1. Brief: decide what the model argues

Write in NOTES.md before touching parts:
- **Subject and moment.** What is happening? Pose the subject in that instant: a bird at take-off, a
  tortoise lifting a foot over a stone, a shop at opening time. "A model of X" is not a moment.
- **Signature features (2–3).** Without these the subject is unrecognisable. Everything else can be
  approximate.
- **Scale and size.** Anchor the scale to the hero parts (wheel diameter, a minifig, a dish or a window
  part). Set a footprint and a rough piece count. Two scales in one model, such as a micro village on a
  big creature, are a legitimate and charming choice.
- **Palette.** 3–5 colours at about 70/20/10, plus one accent, often the complement of the main colour.
  Research the real subject's colours, then simplify. Muted, realistic colours read as a model;
  saturated primaries read as a toy.
- **Texture plan, region by region.** For each surface name its construction direction, its material
  vocabulary, its depth planes and its detail density. Write "no plain vertical brick walls anywhere"
  and mean it.
- **Story.** Plan 1–3 small moments where the eye lands, with at least one per main view. Story is planned
  now, not sprinkled on at the end.
- **Build order as clumps.** Base → structure → big masses → surface panels → signature details → story →
  life.

**Inputs other than a prompt:**
- **A photo of a real object.** Extract the silhouette from 2–3 sides (guess the hidden ones), proportions,
  materials, colours and the real-world details at this scale: the joints, panel lines, scute patterns and
  window rhythms. Replicate the subject's own pattern, not a generic stand-in for it.
- **An AI concept image of a set.** Treat it as the art director's sketch. Keep its composition, palette and
  mood, but re-derive every surface as real parts. AI images often show impossible part geometry, so never
  copy one stud for stud.
- **An existing set to modify.** Start the project from it (`project {"action":"open","path":P,"create":true,"import":"set.ldr"}`; the
  imported parts arrive as one draft under your name, and your changes stack on top). Keep its scale and design
  language, change only what the request asks for, and check that the new parts match
  the old style: the same colour logic and the same detail density.

### 2. Reference: a 3D blockout when no reference exists

When there is no image, or the image shows only one side, make one with `blockout.py`. Use primitives in
stud units (box, sphere, ellipsoid, cylinder, cone, torus, capsule, prism, revolve), with union and cut and
a colour for each part. Then:
- `render()` a concept sheet. Judge proportion and silhouette here, where changes are cheap. Is the dome
  high enough to read as a tortoise and not a turtle? Is the tower too tall for its island?
- `to_clump("/abs/ref.ops.json")` fills the blockout at 1 stud × 1 plate. Put it in its own reference
  project (`project {action:"open", path:"$D/ref.sb", create:true}`, then `edit {ops_file}`) and `look` at
  it. **Every feature that disappears or turns into stairs there needs a technique.** That list is your
  technique plan: the V-front of a van, the taper of a tower, the curve of a shell.
- `slices()` prints layer maps to build from.
- During the build, `look` at the model and at `ref.sb` from the same views to catch drift in proportion
  and silhouette.

With a photo, the photo is the reference. Write down its proportions in studs and plates in NOTES.
`look {compare:{page:"/abs/photo.png", view:[yaw,pitch]}}` puts it beside the model from one camera.

### 3. Technique plan: choose a better answer for every plain one

For each region, pick deliberately. The table lists the plain default and the better options. It is a
starting point; invent beyond it.

| Plain default (avoid) | Better options |
|---|---|
| Vertical wall of studs-up bricks | Running bond with masonry/grille/log bricks; SNOT tile panels with seams placed as panel lines; recessed panels; string courses; quoins; mixed-material bands |
| Exposed studs on a "painted" surface | Tiles; SNOT so the surface faces out; a few studs kept on purpose as texture (soil, cobbles, foliage) |
| Staircase curve (stacked bricks) | Curved slopes in bands sized to the terrace (dome.py); round bricks and corner-round panels; macaroni/quarter-round pieces; facet bricks in octagons; hinged walls; clipped panels |
| Square tower or column | Octagon of facet bricks; ring of corner-round panels; round bricks stacked with offset round plates as rings |
| Flat colour = "texture" | Relief: seams, recesses, ledges, grilles, studs against tiles, round against square, things that cast small shadows. Colour variation alone still reads flat. |
| One part type repeated (circles everywhere) | The subject's real pattern: tessellating polygons, feather shingles, panel lines. Every instance different in size, angle, or detail. |
| Symmetric copy-paste | Mirror the structure but vary the surface; asymmetric composition balanced by a counterweight |
| Square windows and holes | Rounded corners (quarter tiles, curved slopes), recessed glass, surrounds, sills, shutters, something designed behind the glass |
| Heavy element hung from one plate | Carried from below and clamped from above; bonded through several layers; corbelled courses each resting on the one below |
| Flat baseplate | Layered terrain with paths, plants spilling over, a frame or stand; the model breaks the base's edge |

Search the library by **shape**, not category: "which part already is this shape, from any side, or upside
down?" Propellers become windmill sails, frogs become blossoms, tooth plates become claws, a dish becomes a
lighthouse roof, grille tiles become shutters. Aim for at least one double take per view.

### 4. Build clump by clump

A **clump** is a small group of parts, usually 5–60, that together make one element of the build: a leg,
a SNOT scute panel, a window with frame, glass, shutters and sill, a roof ridge, a tree, a band of a dome.
Do **not** place parts one at a time. Do **not** write the whole model as one script and run it once. Think
in clumps, place a clump in one call, look at it, improve it, then go on.

With D=runs/design/<name> and P the absolute path of `$D/<name>.sb`, every call below also takes `"project": P`:

```text
project {"action":"open","path":P,"create":true}           # once; add "import":"set.ldr" to start from a set
edit    {"label":"base","step":true,"ops":[{"op":"add","parts":[
          {"part":"3031","color":288,"at":[0,0,0]},
          {"part":"3001","color":72,"at":[0,-24,-20],"rot":"yaw90"}]}]}   # one clump = one batch = one STEP
select  {"ids":"last","name":"leg-fr"}                     # name the clump
edit    {"label":"leg-br","ops":[{"op":"copy","ids":"leg-fr","by":[0,0,120]}]}   # the same clump again
where   {"part":"3023b","near_ids":[40,41],"rot":"pitch90"}   # legal seats, numbered, saved as set c1
edit    {"label":"flank-l","ops":[{"op":"place","from":"c1","pick":2}]}
verify  {}                                                 # the checker's report, errors in red
look    {"ids":"flank-l","views":["left","iso"]}           # judge it (see below)
edit    {"label":"head up","ops":[{"op":"move","ids":"head","by":[0,-8,0]}]}   # shift whole clumps, re-checked
```

Each edit replies with what changed (`added 5 (#7-11)`), with any problem among the changed parts
(`Warning: … #8 FLOATING`, `LOOSE …`), and with a picture from a view where the change shows. The new
parts are outlined in orange with id badges. A batch is all or nothing and is collision-checked once, after
its last op, so intermediate states may overlap as long as the end result does not. A failed batch changes
nothing. Its reply names the op and the part in the way and how far to move to clear it ("clears if moved by
[0, -6, 0] ldu"). For a single part it often also offers the nearest legal seats as a set `cN`. Its picture
shows the attempt in red with the clashes boxed in orange. `dry_run:true` checks and pictures a batch
without proposing it.

**Repetition is one op, not a hundred.** Walls, rows of tiles, fences, roof courses and fields of studs:
- `pattern` repeats a part, a list of parts (`parts:[…]`) or LDraw lines along 1–3 directions. With
  `"units":"grid"` on the edit, `{op:"pattern", part:"3010", color:"tan", at:[0,0,0],
  along:[{by:[4,0,0],count:8},{by:[0,3,0],count:6}], bond:{offset:[2,0,0]}, colors:["tan","dark tan"],
  seed:3, skip:[{from:[6,0,-1],to:[10,9,1]}]}` makes a running-bond wall with mottled colour and a door
  opening. Colours cycle per part, per row (`colors_by:"row"`), or are picked at random with a `seed`.
  `skip` boxes leave out every part that reaches into them (doors, windows).
- `fill` lays one brick size through a box in layers: `{op:"fill", part:"3001", from:[0,0,0], to:[12,9,8],
  bond:true, ends:"3003"}` (grid units again). `bond:true` staggers the layers; `ends` closes the gaps a
  bond leaves at row ends; the reply says if any stay open. Hidden cores, plinths, solid masses.

The whole pattern is checked once and answers with one picture. Use it for the plain repetition, then break
the rhythm by hand (principle 5).

`look` pictures the whole model. With `ids` (a clump name works) it zooms in on them, outlined in orange
with the rest greyed out, and adds a small inset of the whole model. The views are named
(front, back, left, right, top, bottom, iso) or `[yaw, pitch]` pairs: yaw 0 looks from the front and 90 from
the right, and pitch 90 looks down. Up to four views go in one picture. `isolate:true` draws only the focus,
and `hide` takes parts away so you can see inside. Edits already return a picture, so use `look` for the views
the edit didn't show.

Parts go in as `{part, color, at, rot}` in LDU, as `{parts:[…]}` for many, or as LDraw lines
(`{ldraw:"1 72 0 -24 0 1 0 0 0 1 0 0 0 1 3001.dat\n…"}`). **To mate connectors** (side studs, clips, bars,
hinges, pins), ask `where` rather than computing the pose. It lists the legal poses nearest first, with one
numbered ghost per panel, and different seating depths come back as different candidates. By default it
seats studs in the orientation you give. For SNOT, pass a `rot` (`"pitch90"`) or `connectors:true`, which
tries every connector type and orientation. `facing` only filters the seats by stud direction; it does not
turn the part. `where` also takes `ids` instead of `part`, and then it finds seats for an existing clump as
one rigid piece, which `place` moves there. That is how to make a SNOT panel. Build it flat, studs up,
somewhere clear, and `select` it as "panel". Turn it with `{op:"rotate", ids:"panel", axis:"x", angle:90}`,
then call `where {ids:"panel", near_ids:[…], connectors:true}` to seat it on the side studs. Without
`connectors:true` (or a `facing`), `where` for a clump offers only plain studs-up seats and lays the panel
flat. Every candidate `where` offers has already passed the checker.
`connect` joins one named connector to another (the names come from `inspect`), and `hinge` swings a rigid
chunk about a hinge, turntable or ball joint.

To iterate on a clump, change it in place: `move`, `rotate`, `paint`, or `remove` it and add the new version
in the same batch (`[{"op":"remove","ids":"flank-l"}, …]`), then `select` the name again. Or withdraw its
draft with `project {action:"withdraw", ids:[17]}`; the draft number is in each edit reply and in `project
{action:"drafts"}`.

After every clump, run `verify` and look at the pictures. `verify` paints COLLISION and CONFLICT parts red
(lettered A, B…) and FLOATING groups (F1…) on a grey model, starts with the verdict, and lists the warnings
(LOOSE, UNVERIFIED) after the errors. `verify {weakest:true}` names the weakest cut in the model, and
`between:{a,b}` gives the strength between two parts or clumps.
**Fix problems before moving on and look at the image every time.** Ask: is this clump the best version
of this element? Is it plain anywhere? Does it match its neighbours' detail density?

**Generated clumps** are for masses that are tedious by hand and irregular enough that `pattern`/`fill`
can't make them: a sculpted core, a dome, noise terrain, a mosaic. A generator in `gen/` builds ONE clump
with dome.py, sculpt.py or terrain.py (grid units inside: x studs right, y plates up, z studs toward the
back) and saves it as an ops file, which goes in as one edit:

```python
import sys; sys.path.insert(0, "skills/lego-design/scripts")
import dome
from clumps import Clump
H = dome.field(14, 10, lambda x, z: ...)        # target top height in plates (nan = empty)
c = Clump("shell band 2")
dome.band(c, H, [0, 2, 4, 6, 9], 2, origin=(0, 0), colour=paint, fill="dark brown")
c.save("/abs/runs/design/tortoise/ops/shell-2.json")
```

```text
edit {"ops_file":"/abs/runs/design/tortoise/ops/shell-2.json","step":true}
```

The file holds the clump's ops (`anchor:"corner"` adds in grid units) and its label; the reply is the usual
check and picture. Parts a generator marks optional (`put(…, optional=True)`, such as terrain caps) go in
with `drop_clashes:true`: the ones that would clash are left out and counted in the reply. A generator that
needs the model built so far takes heights or ids as arguments; read them with `project {action:"parts"}`
or `select {box}`. Never build a whole model in a script and import it: build clump by clump, so every clump
is checked and seen.

Generation is not an excuse for monotony. Paint generated surfaces with a colour function that draws the
real pattern, carve pockets (`skip=` in dome.py) for hand-built details, and break them up with hand clumps
on top.

**Sub-builds: build a piece apart, then attach it.** Figures, vehicles, roof panels, anything easier to build
upright or alone, and anything a sub-agent builds in parallel, is a sub-build **inside the same project**:
1. Build it off to the side, clear of everything (for example 20 studs out, `x+400` LDU), with every edit
   labelled `"label":"roof: …"`. Give each sub-agent its own spot (and, if it runs in its own process, its
   own agent name; see "Who you are").
2. Name it as you go: end the first batch with `{op:"group", ids:"last", name:"roof"}`, and later batches
   with `{op:"group", ids:["roof","last"], name:"roof"}` (or `select {box, name:"roof"}`). Group names work
   wherever ids do. Sub-agents sharing your name must not rely on `"last"` across calls; name pieces instead.
3. Check it alone: `look {ids:"roof", isolate:true}` and `verify {ids:"roof"}`. While it sits aside it reports
   `FLOATING` (a separate group); that is expected until it is attached.
4. Turn it while it is still aside (`rotate {ids:"roof", axis:"y", angle:90}`), then attach it:
   `where {ids:"roof", near_ids:[…], connectors:true}` and `edit {ops:[{op:"place", from:"cN", pick:k}], step:true}`.
   For a known seat, `connect` joins one connector to another.
5. A repeated piece is built once: `copy {ids:"wheel", by:[…]}`, or `mirror` it for the other side.

Use `group`, not the `subbuild` op, while designing: the instructions planner finds sub-builds and repeats
(×N) by itself.

**Structure first, always.** Plan how each clump is held before its look:
- Every part must be carried from below or clamped. A cantilever is bonded back into the body through
  several layers. Nothing heavy hangs from a single plate, and a part held only from above is a defect even
  if the checker accepts it.
- Bond across seams: the next layer's parts bridge the joints of the layer below, like running bond. Lay
  plates cross-wise.
- Hidden structure such as cores, decks and carrier walls with side-stud bricks is real structure: build it
  as its own clump before the skin that hangs on it.
- Round parts have no studs in their cut corners. Don't stack square parts there.
- `LOOSE … held only by later piece(s)` is a step-order note and fine while designing. More than one group,
  or `FLOATING`, is not fine.

### 5. Critique every round, honestly

Between milestones, `look` from the four corners and the top (`"views":[[45,30],[135,30],[225,30],[315,30]]`)
takes a second, so do it often. After each structural milestone and before showing anything, make a box-art
render with `publish {kind:"studio", size:1200, wait:120}` (a background job on your view, drafts
included; `high_quality:true` for the final one). Critique as a reviewer would, and write the critique into
NOTES:
- **Silhouette.** Can you name the subject from its outline in each view? Any boxy outline?
- **Squint test.** 1–3 focal points against calm fields? Or noise everywhere, or blandness everywhere?
- **Signature features.** Do they read first?
- **Texture.** Is any surface a single part type in a single colour? Any exposed stud carpet that isn't
  meant as texture? Any smooth large part with no detail?
- **The subject's own pattern.** Does it replicate the real thing (scutes tessellate, feathers overlap,
  bricks bond), or a generic stand-in?
- **Repetition.** Identical elements in a row? Make each instance different: size, angle, colour or detail.
- **Corners and joins.** Colour continuity round corners, gaps under tapered parts, stray studs.
- **Story.** Is something happening, and is it visible from every side?
- **Structure.** Would it survive being picked up?

Each round should find 3–5 real problems. **The first legal version is never the good version.** When the
user critiques, take the critique to its root: "the neck looks hung" means fix the load path, not the
cosmetics. Record the lesson in NOTES so it is not repeated.

### 6. Life pass and finish

Add the accent, the story props, the small jewels (one per panel, not a carpet), and plants spilling over
edges. Check the base or stand and the framing. Then:
- `verify {}` must give `RESULT: LEGAL (verified)` and one group. Parts with no connector data (tyres, some
  flexible parts) may stay UNCHECKED if they sit on their host without collisions. A hold the checker
  cannot model can be declared with a `0 !BENCH ASSERT i j note` line in an imported .ldr; use it rarely
  and say so in NOTES.
- Make final renders: `publish {kind:"studio", high_quality:true}` from a hero angle, plus `look` views from
  the four corners.
- Export the model (`project {action:"export", path:"$D/out/model.ldr"}`) and write the part count
  (`project {action:"inventory"}`) and the design summary into NOTES.

### 7. Instructions (optional)

Only when asked. `publish {kind:"instructions", wait:600}` plans a LEGO-style booklet from the model you see:
it finds a build order itself (base first, course by course, sub-builds for parts that must be built apart,
×N for repeated sub-builds) and writes step pages and a PDF into the project. `plan_only:true` returns the
step plan fast, without images. Then read a few pages back as images. How to shape a design so its booklet
reads well, and what to check, is in [references/instructions.md](references/instructions.md).

## Facts that save time

- Mating usually offers several depths (flush, pushed through). `where` lists them as separate candidates,
  so look at the panels before you pick.
- `where` can miss a mate that the checker accepts. Then put the part in with `add` at the pose you work out
  from both parts' connectors in `project inspect` (a 3679 sits at its 3680's origin), or use `connect`
  with the two connector indexes; the edit's check judges it.
- Colours are LDraw numbers or LDConfig names (`"pearl gold"`, `"dark bluish gray"`). `project
  {action:"colours"}` lists the common ones; any LDConfig name works.
- Tapered parts' bounding boxes are asymmetric. Check with `project inspect` before using `anchor:"corner"`
  on round and odd parts.
- Doors hinged into frame 60596 report a small collision. Build doors as recessed panels or open ones
  instead.
- 2x2 turntable halves don't mate in the checker. Use the 4x4 turntable 3403 + 3404.
- Parts that have moved in the library (3040 → 3040b, 3665 → 3665a, 60481 → 60481a, 4032 → 4032a) need
  the new name; `search` gives the current one.
- `publish` jobs can exceed 2 minutes. Pass `wait` or check them later with `publish {job}`.
- **The checker does not see gaps.** A hollow round wall of corner-round or macaroni bricks can show
  see-through slits between the parts, and `verify` will not report it. Back round walls with a dark core
  (black or dark grey plates/bricks inside) so the slits read as shadow.
- **Some decorative parts have no bottom connector** (plants such as 49577, some animals and accessories).
  Run `project {action:"inspect", part:"49577"}` before planning around one. Mount it by its bar, clip or
  pin, or choose another part.
- **Metal colours**: pearl-gold 297 (brass), metallic-copper 300 and copper 134, pearl-light-gold 142,
  flat/pearl-silver 179, cool-silver 296, metallic-silver 80, pearl-dark-gray 148.

More detail: [references/tools.md](references/tools.md) (every tool's arguments and the generator APIs) and
[references/case-studies.md](references/case-studies.md) (three designs, what went wrong in each, and how
the critique fixed it).
