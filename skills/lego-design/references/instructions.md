# Visual instructions (optional)

Only make a booklet when the user asks for one, or when the design is really going to be built. A design
is finished once it checks and passes critique. The booklet is a separate deliverable.

## The tool

```
publish {"kind":"instructions", "size":768, "wait":600}        # pages + PDF of the model you see (drafts too)
publish {"kind":"instructions", "plan_only":true, "wait":120}   # the step plan only: fast, no images
publish {"job":"j3", "wait":600}                                # collect a job started earlier
```

The job runs in the background. A 1,500-part model can take many minutes, so start it, carry on, and
collect it with `job`. The pages and PDF are stored in the project: `project {action:"assets"}` lists them,
and `project {action:"export", path}` writes them out. The human can do the same from the SuperBrick
window (Instructions panel).

**The planner picks its own order.** It does not follow your edit steps. It takes the finished model apart
in reverse, piece by piece, checking that every piece can come off in a straight line. It then reverses
that sequence and cleans it up:
- the base first, then layer by layer;
- stud-connected clusters that join the model through side studs, clips, hinges or other articulated
  connections become sub-builds, each finished before it is attached;
- a sub-build that is built two or more times is shown once, with ×N;
- single-piece sub-builds are folded back into the main sequence.

Each page has a parts callout, the new parts marked, and arrows. A model with no buildable order fails
with the reason and a `plan.json`, and nothing gets labelled verified. Fix the model, not the planner.

## Make it plan well

1. **Check first.** `verify` must say `LEGAL (verified)` or at least have no COLLISION, CONFLICT or
   FLOATING. Every piece the planner cannot connect becomes an issue.
2. **Connect, don't rest.** A piece that only touches cannot be ordered. Each one needs a real link
   (stud, clip, pin, hinge, ball…). UNVERIFIED parts (no connector data) are treated as solid blocks.
3. **Assemblies that come off in a straight line.** A piece pushed in under an overhang, or captured
   between two others from both sides, has no withdrawal path. If `plan_only` reports one, rebuild that
   corner so the piece can go on before its neighbours close it in.
4. **Sub-builds by design.** SNOT panels, heads, wings, trees and window units that attach through side
   studs or clips are found as sub-builds automatically. Repeat units by `copy` (exact copies), so they
   share one ×N block. A mirrored pair is two blocks.
5. **Read pages back.** Look at a few pages as images. Can you tell where every new part goes from the
   picture alone? Does the callout match the marked parts? Is a step hiding its new parts behind earlier
   ones? If something is wrong, change the model (connections, a split clump), not the renderer.

## The LDraw file

`project {action:"export", path:"/abs/model.ldr"}` writes your view with your edit steps as `0 STEP`
blocks, in step order. Write steps the way a builder works (bottom to top, structure before skin), and
`{op:"restep", ids, after}` moves parts into an earlier step. `verify` LOOSE points to a part that comes
before its support. This file is what the `bftb-transcribe` skill works from for text-only instructions
(blind builders).
