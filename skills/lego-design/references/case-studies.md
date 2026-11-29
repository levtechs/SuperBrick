# Case studies: what went wrong, and what fixed it

Three designs were built while developing this skill. Every critique below led to a real fix. Read these to
calibrate your own critique: they are the mistakes a capable builder makes when moving fast.

## 1. VW T1 camper (about 200 parts)

| Version | Problem found by rendering and critique | Fix |
|---|---|---|
| v0 | The body sat too high above the wheels, and the ride height read as a toy | Dropped the body. Axle bricks moved inside the body, so the tyre tops reach the arch edge |
| v0 | The V-front vanished in the voxel preview | A SNOT face sub-model, built flat and pitched 90° onto side studs, with the V drawn by cut tiles |
| v0 | Roof slopes faced the wrong way; the roof was all studs | Curved slopes at the ends and a tiled roof |
| v1 | Opaque windscreen; a wall of the wrong colour in front | Windscreen in trans-black; colour continuity around the corners |
| v2 | The rear was plain | Tail lights (round plates on bricks with side studs), a grille, and seams placed as door lines |
| v3 | A static object | Story prop: a coral surfboard on a roof rack, the complement of the teal body |

**Lessons**
- Scale comes from the hero parts (the wheels).
- The signature features (the V-front and the two-tone body) get the technique budget.
- Seams are panel lines, so place them as the real van's panel lines.
- A legal model is not yet a good one.

## 2. Lighthouse island (about 400 parts)

User critique after v0: *"composition good; still flat in places; the main shaft lacks detail and texture;
the base has colour variation but still lacks texture; lacking story."* Then, after v1: *"texture getting
better but still pretty flat, you are only using bricks going vertically: no tiles, SNOT, unique pieces."*

**What was wrong**
- The shaft was smooth corner-round panels in bands, a large smooth part with no detail on it.
- The island was per-cell random heights. That read as gravel, not rock.
- Colour noise had been used as a substitute for texture.
- Every surface was studs-up.

**What helped**
- An octagonal faceted shaft of 2462 facet bricks with embossed bricks in the white bands.
- Staggered windows climbing the shaft.
- A corbelled black gallery with a fence railing and a lit trans-yellow lantern.
- (Planned) rock built as big planes, with a story around the keeper's cottage.

**Lessons**
- Colour variation is not texture.
- A large smooth part is a texture debt.
- Include the real subject's details at this scale.
- Plan the story; don't add it at the end.
- The user also pointed out that an existing official set was already the inspiration, so the next design
  had to be original.

## 3. "Wandering Isle", a giant tortoise carrying a micro village (about 1600 parts)

An original subject with two deliberate scales: a big creature and a micro hamlet on its back. Its moment
is a front foot lifted over a stone. Built clump by clump.

| Round | User critique | Root cause | Fix |
|---|---|---|---|
| 1 | *"I've never seen a tortoise so squarular! And why are all of the shell round things the same?"* | The shell was built as walls with flat SNOT panels on four sides: a box. The scutes came from one recipe, copied. | `dome.py`: a dome from a superellipse plan and power profile, built in bands skinned with curved slopes. Every scute was drawn individually. |
| 2 | (requested) SNOT texture on the sides, each one different, not extruding much | | 9 hand-made roundel clumps on side-stud carriers, each one different |
| 3 | *"You are using the generic circular pieces instead of replicating the tessellating polygonal pattern of tortoises. This is the type of detail that matters."* Also: the neck connection looks structurally weak | A generic stand-in (circles) was used for the subject's real pattern | Tessellating polygon scutes: SNOT panels whose diagonal seams are staircases of 5091/5092 cut tiles, with raised areolas and grille marginals |
| 4 | *"Make sure it is continued across the sloping sides of the shell, not just the vertical ones."* | The pattern stopped at the panel edge | The dome's colour function draws the seams as polylines in an unwrapped (arc length, height) map. The seams that leave the panel top continue at the same 45°, then branch into a costal/vertebral zigzag that differs on each flank. |
| 5 | *"You didn't solve the core issue behind the neck. It is still being held up from the top by a single plate… corners sticking out and thin… not held up from below."* | The neck hung from bricks clipped under the belly. The visible 4x6 plate had square corners | The neck root stands **on** the belly plate inside a notch carved in the shell, and the shell band above clamps it. Each round course corbels forward and rests on 3/4 of the course below. All the parts are round. The head turns on a 4x4 turntable. |

**Lessons**
- **Look at the silhouette first.** A box with nice panels is still a box. Rounding a mass is a structural
  decision (bands, slopes, dome.py), not surface decoration.
- **Replicate the subject's actual pattern.** A generic part repeated is the tell-tale of a beginner
  design. Draw the pattern: every element unique, tessellating, and continuous across the changes in
  construction direction.
- **Fix the load path, not the look of it.** "Looks weak" means: trace how the weight reaches the ground.
  If a part is held only from above, rebuild it so it is carried from below and clamped from above.
- **Round parts have no studs in their cut corners.** Anything built over those corners floats. Carve
  those cells in generated masses.
- Generated masses need hand clumps to break them up: carriers, panels, the neck root, the village.

## 4. Mark V diving helmet (286 parts): a fresh agent's first run of this skill

A test of the skill: an agent with no other context designed an antique brass diving helmet on a wooden
stand. It came out LEGAL (verified) and in one piece, and it reads clearly as the subject: a copper dome,
three pearl-gold port rings (grilles on the sides, dark glass in front), a bolted collar whose studs are
the bolts, a plaque, a starfish and kelp.

What still looks amateur, in the agent's own critique, and the general lesson behind each:
- **The bonnet is a straight cylinder over a flat bottom, so it reads as a barrel.** Round forms must curve
  in at the bottom as well as the top. See the lower-half recipe under dome.py in tools.md.
- **The shoulder plate, rows of 1x1 slopes, reads as a tiled hip roof.** Small slopes in rows say "roof"
  whatever their colour. Large smooth surfaces want large curved slopes or SNOT tiles, not a carpet of
  small slopes.
- **All three ports are the same size**, though the front one is bigger on the real helmet. Get the
  subject's proportions from a reference, not from what is convenient.
- **The story props are small for the stand.** Props must be scaled to the composition, not to the parts
  at hand.

The friction it hit has been fixed in the tools and docs:
- `--views` now takes commas.
- The `$K`/`$S` naming is consistent.
- `move` and `colours` commands were added.
- Attach errors name the missing connector.
- The look renders are cheaper.
- The dome limits, see-through gaps, connector-less decorative parts and metal colours are documented.
