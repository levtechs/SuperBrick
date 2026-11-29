# Parts and techniques that pass the checker

This is a starting vocabulary, not a limit. Every entry here was placed and checked. Before you design
around a part, still check its size and connectors with `project {action:"inspect", part:"PART"}` (a
labelled picture of every connector) or `search` (sizes in studs and plates).

Units: x studs × y plates × z studs. "Unturned" means the orientation at yaw 0.

## Professional craft, distilled

**Designer process**
- List the 2–3 defining features, protect them, and cut the rest. The Countach kept its doors and dropped
  the pop-up lights.
- Hero parts fix the scale. For the Statue of Liberty, the torch dish size set the size of the whole
  model.
- Design starts in one of two places: an element or technique that sparks an idea, or the subject itself.
- Prototype, get it reviewed, rebuild. A model can read well at a distance and still be wrong up close.

**Building experience and texture**
- The building experience matters even for display models: hard steps alternate with calm ones, and there
  are no single-part steps.
- Internal cores are never exposed partway through the build.
- "Old world" textured subjects suit LEGO. Very clean surfaces show every shadow line and defect.

**SNOT and stud maths**
- 1 brick = 3 plates, and 2 studs = 5 plates.
- A 1x2 brick on its side is 1 brick + 2 plates tall.
- A side stud on a 1x1 or 1x2 SNOT brick sits 1.25 plates below the brick's top.

**Reviewers praise:**
- clever grid manipulation and contour "illusions";
- flush panels and a solid, locked feel;
- nice part usage (NPU), simple building that gives a surprising result, and low repetition.

**Reviewers criticise:**
- repetition, stray studs, mismatched curve joins, and straight lines where the real form curves;
- overhanging tiles, light bluish grey standing in for chrome, and textureless facades;
- small bases, lifeless poses, and single-part steps.

## Construction directions

| Want | Parts and technique |
|---|---|
| Studs out to one side | 87087 (1x1, 1 side stud, c0), 11211 (1x2, 2 side studs on one face), 30414 (1x4, 4 side studs), 4733 (1x1, 4 sides), 26604, 47905. 99780/99781 brackets. |
| Panel standing on side studs | Build it flat, studs up, as a clump, then turn it a quarter about x (`rotate {ids, axis:"x", angle:90}`, or -90 to face the other way; check with `look`) and seat it with `where {ids, near_ids, connectors:true}`. Its rows land on the carrier studs when the carriers sit at the right height (2 studs = 5 plates). |
| Tiles on side studs | 3070b/3069b/2431/6636 mate directly on side studs. 98138 round 1x1 on a side stud makes a scale or rivet. `where {part, near_ids, connectors:true}` finds the flush seat. |
| Upside down | 3665a inverted slopes and 24201/13547 inverted curves under overhangs. Brackets or a studs-down core. |
| Turning | 4x4 turntable 3403 + 3404 (`connect` the top's connector to the base's, then `hinge {part, angle}`) for heads and turrets. (The checker does not mate 2x2 turntables.) |
| Free angles | Hinge bricks and plates, clips on bars, ball joints. `project inspect` shows the connector kinds; `hinge {part, angle}` sets the angle. |

## Curves and round forms

- **Domes and shells.** `dome.py` stacks bands of 2 or 3 plates and covers each terrace with a slope whose
  run fits it: 54200 cheese (1 stud), 11477 curved 2x1, 50950 curved 3x1, 61678 curved 4x1, and 15068
  curved 2x2. Steep sides get short pieces and gentle tops get long ones, so the outline reads as one
  curve. Paint it with a colour function and carve pockets with `skip=`.
- **Cylinders**:
  - 4x4 round brick 87081 (origin at the centre), 4x4 round plate 60474, 8x8 round plate 74611 (origin at
    the top centre).
  - 2x2 round brick 3941, 1x1 round brick 3062b.
  - Corner-round panels, origin at the top centre corner (use `anchor="origin"`, and `R.yaw(90k)` ×4 makes
    a full ring): 30562 (4x4x6) and 4041 (4x4x3) give an 8-stud ring; 6059 and 12818 (3x3x6) give a 6-stud
    ring.
- **Macaroni and quarter pieces**: 85080 (2x2 corner round brick), 5852 (2x2 quarter circle with curved
  top), 2577/48092 (4x4 corner round), 5152 (3x3), 25269 (1x1 quarter tile), 27925 (2x2 quarter tile).
- **Octagons from facet bricks.** 87620 (2x2 strip), 2462 (3 cells), 14413 (4), 6107 (5). Unturned, the flat
  face points back-left. Yaw 0/90/180/270 puts the facet on the BL/BR/FR/FL corner. 2462 gives a nearly
  regular octagon. Wedge plates 2450 (3x3, cut corner) and 26601 (2x2, cut corner) cut the octagon's floor
  plates (FR 0, FL 90, BL 180, BR 270).
- **Tapers.** 3040b, 60481a and 4460b are 1 wide × 2 deep and 3, 6 and 9 plates tall. Unturned, their high
  end is at the back. The cheese slope 54200 is about 2 plates tall.
- **A round part has no studs in its cut corners.** Never stack square parts over those corners: they
  float.

## Surfaces and texture (relief, not just colour)

| Effect | Parts |
|---|---|
| Ribs and growth rings, louvres, shutters | 2412b grille tile 1x2, 2877 grille brick 1x2, 61409b grille slope, 71752 ribbed 2x2 brick |
| Masonry | 98283 and 15533 embossed bricks, offset 1x1/1x2s in 3–4 greys, some pushed in or out |
| Diagonal seams and polygons | 5091 / 5092 1x2 cut tiles (left / right 45°), 7828 / 7829 2x2 cut tiles, 35787 triangular tile, 27263 2x2 corner tile without its corner, 26601 cut corner plate, 22385 pointed tile |
| Rounded ends and soft edges | 24246 1x1 tile with a rounded end, 1126 1x2 tile with rounded ends, 5520 2x2 with a rounded end, 48995 |
| Rivets, scales, spots | 98138 round 1x1 tile, 6141/4073 round 1x1 plate, 4032a 2x2 round plate, 15535 2x2 round tile with hole, 80677 splat tile |
| Claws, teeth, toes | 49668 tooth plate (it has a rubbery hinge-like shape), 15070 tooth, 54200 cheese as blunt toenails |
| Water | trans-clear/trans-light-blue tiles and curved slopes; a tile rotated off the grid means splash; dark-blue studs show a surface |
| Foliage | many small leaves in clusters, 2–3 greens plus an accent; 2423, 6255 plants; 3742/4727/6017/98262 flowers |

**Colour variation alone is not texture.** Texture is seams, recesses, ledges, studs against tiles and
round against square: things that cast small shadows. Vary the colour **within** a material (70/20/10 of
related tones) for age.

## Windows, doors and buildings

- Windows: 60592 (1x2x2) with glass 60601; 60593 (1x2x3) with glass 60602; 60594 with glass 60603. The
  glass sits offset toward +z.
- Shutters: 3581 and 3582. Grille tiles 2412b also work as micro shutters.
- Doors: 60596 (1x4x6 frame) with 60623/60621. **The checker reports a door hinged in this frame as an
  ~8 LDU³ collision** (a false positive, and edits refuse collisions). Build a recessed door panel or leave the door out of the frame.
- Arches: 3659 (1x4), 15254 and similar. Round the window heads with quarter tiles or curved slopes.

## Small-scale and nice part usage that worked

- Windmill sails: the 2479 propeller on a 3673 pin. Mount it with 6541 (pin-hole brick, yaw 180), then
  `3673 c0 > brick c2` and `2479 c16 > pin c0`.
- Lighthouse roof: the 30065 dish on a single stud (its c1 axle hole), raised on a 87580 jumper. Cone 4589
  on top. (The cone has no anti-stud, so it cannot be stacked on another cone.)
- Chimney smoke: 4073 white plus trans-clear round plates stacked above a 3062b.
- Cypress: 3062b stack plus 4589 cone in dark green. Round trees: leaf pieces on a 1x1 round trunk.
  Plant leaves 2423 collide on a 1x1 trunk; give them a plate to sit on.
- Village roofs at micro scale: 54200 cheese slopes in a row; sand-blue for slate, dark red for tile.
- Surfboard 90397 on a rack of 3710 + 15573 jumpers (use `anchor="origin"`).
- Wheels: rim 18976 (axle hole) with tyre 18977 is 3 studs in diameter. The tyre has no connector data, so
  it stays UNCHECKED; that is acceptable. Axle 3707 in 3700 technic bricks.
- Microfig 85863 for micro-scale people.

## Structural patterns

- **Carried, not hung.** A neck, arm, balcony or boom is a cantilever. Its root stands on something and is
  clamped by the layer above, and it is bonded back into the body over several layers. Each corbelled
  course rests on at least 3/4 of the course below. A single plate gripped from above is a defect.
- **Bond the seams.** Cross-lay plates in alternate layers (`sculpt.fill` does this). Run the bond through
  walls. Bridge every joint of a carrier wall in the next course.
- **Hidden structure is a clump of its own.** Examples: pillars and a cross-laid deck inside a shell; a
  carrier wall of 30414/11211 behind a SNOT panel; legs as a core with a rounded skin.
- **Lift the hidden core out of sight.** Make the visible parts carry the colour pattern and keep the core
  in one dark colour.
