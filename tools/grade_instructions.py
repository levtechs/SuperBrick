"""Grade a generated instructions folder: build order, step sizes and camera.

    python3 tools/grade_instructions.py OUT_DIR JOB.json

Reads OUT_DIR/plan.json (always written) and OUT_DIR/pages.json (written by a
full render). Lower is better for every count except steps per page run."""
import json, sys
from collections import Counter
import numpy as np

out, job = sys.argv[1], sys.argv[2]
plan = json.load(open(f'{out}/plan.json')); refs = json.load(open(job))['parts']
steps, groups = plan['steps'], [set(g) for g in plan['groups']]
R = [np.array(r['rot']).reshape(3, 3).T for r in refs]
pos = np.array([r['pos'] for r in refs], float)

def up_of(group):
    votes = Counter(tuple(np.round(R[i] @ np.array([0, -1., 0]), 1)) for i in group)
    v = np.array(votes.most_common(1)[0][0]); return v / np.linalg.norm(v)

sizes = Counter(min(len(s['added']), 6) for s in steps)
insert = Counter()
for s in steps:
    if s['kind'] != 'part' or s['direction'] is None: continue
    for ids, d in s.get('moves') or [(s['added'], s['direction'])]:
        c = float(np.array(d) @ up_of(groups[s['group'] - 1]))
        insert['from below' if c > .7 else 'from above' if c < -.7 else 'side'] += len(ids)
# Base first: when are the pieces on the floor of the model placed?
order = {}
for k, s in enumerate(steps):
    for i in s['added']: order.setdefault(i, k)
floor = [i for i in range(len(refs)) if pos[i, 1] >= pos[:, 1].max() - 16]
base_when = np.mean([order[i] for i in floor]) / max(len(steps) - 1, 1)
# Subbuilds that start at the top and hang pieces underneath.
first = {}
for s in steps:
    if s['kind'] == 'part': first.setdefault(s['group'], s['added'][0])
topdown = []; hanging = 0
for g, i in first.items():
    members = groups[g - 1]
    if len(members) < 4: continue
    up = up_of(members); heights = {j: float(pos[j] @ up) for j in members}
    below = sum(heights[j] < heights[i] - 4 for j in members)
    hanging += below
    if below > len(members) // 3: topdown.append((g, len(members), below))
subs = [len(g) for k, g in enumerate(groups) if any(s['group'] == k + 1 and s['kind'] == 'part' for s in steps)]
print(f"steps {len(steps)}  joins {sum(s['kind']=='join' for s in steps)}  pieces/step {dict(sorted(sizes.items()))}")
print(f"single-piece steps {sizes[1]}  insertion {dict(insert)}")
print(f"floor pieces placed at {base_when:.0%} of the book (0% = first)  pieces hung under their subbuild's first piece {hanging}, mostly top-down subbuilds (group, size, below) {topdown}")
print(f"subbuilds {len(subs)}  of which <=3 pieces {sum(n<=3 for n in subs)}, <=6 pieces {sum(n<=6 for n in subs)}")
# A finished subbuild left waiting while other things are built: steps
# between the last step that shows only its pieces and the step attaching it.
waits=[]
for j,s in enumerate(steps):
    if s['kind']!='join':continue
    moving=set(s['added']);own=[t for t in range(j) if set(steps[t]['visible'])<=moving]
    if own:waits.append(j-own[-1]-1)
print(f"subbuilds left waiting before attachment {sum(w>0 for w in waits)} of {len(waits)}, longest wait {max(waits,default=0)} steps")
# Jumps from one area of a build to another: consecutive steps on the same
# build whose new pieces are more than 80 LDU from the previous step's.
hops = 0
for a_, b_ in zip(steps, steps[1:]):
    if a_['added'] and b_['added'] and set(a_['visible']) <= set(b_['visible']):
        hops += float(np.min(np.linalg.norm(pos[b_['added']][:, None] - pos[a_['added']][None], axis=2))) > 80
print(f"jumps to another area of the build (>80 LDU) {hops}")
try: pages = json.load(open(f'{out}/pages.json'))
except FileNotFoundError: pages = None
if pages:
    views = [tuple(p['view']) + (tuple(p.get('frame', ())),) for p in pages]
    changes = sum(a != b for a, b in zip(views, views[1:]))
    runs = []; n = 1
    for a, b in zip(views, views[1:]):
        if a == b: n += 1
        else: runs.append(n); n = 1
    runs.append(n)
    print(f"view or frame changes {changes}  short runs (<3 steps) {sum(r<3 for r in runs)}  "
          f"turn icons {sum(bool(p.get('turn')) for p in pages)}  low visibility (<.3) {sum(p['added_visibility']<.3 for p in pages)}  "
          f"arrows {sum(p.get('arrows',0) for p in pages)}  callouts {sum(bool(p.get('callout')) for p in pages)}"
          f"  close-ups {sum(p.get('callout_kind')=='zoom' for p in pages)}")
