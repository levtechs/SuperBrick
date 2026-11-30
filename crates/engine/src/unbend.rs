//! Straighten every hinge in a model file for a while, to make placing pieces easier, then
//! bend them back.
//!
//! Unbending turns each hinged chunk, from the leaves of the hinge tree inward, so its hinge
//! (a click hinge, or a hinge plate or brick) sits at its connectors' default pose. How
//! to undo each turn is kept in the file as a `0 !SUPERBRICK UNBENT` line, relative to the
//! piece the chunk hangs from, so the model can be saved and reopened while straight and
//! bending back still works. Bending back finds each chunk again from the connections, so
//! pieces added to a chunk while it was straight fold back with it.
//!
//! Only the file's own pieces are checked: in a subbuild, clashes with the main model or other
//! subbuilds while straight don't count.

use crate::{connectors, flatten::{snap, square}, Engine, Id, Result};
use glam::{DMat3, DVec3};
use ldraw::model::Line;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

const TAG: &str = "0 !SUPERBRICK UNBENT ";

/// Whether `file`'s hinges are straightened for editing (see [`Cmd::Unbend`](crate::Cmd::Unbend)).
pub fn is_unbent(model: &crate::Model, file: usize) -> bool {
    model.doc.files.get(file).is_some_and(|f| f.lines.iter().any(|l| l.text.starts_with(TAG)))
}

/// One straightening turn, relative to the piece the turned chunk hangs from.
#[derive(Clone, Debug, Serialize, Deserialize)]
struct Turn {
    /// The joint's piece on the turned side and on the side that stays.
    moving: Id,
    fixed: Id,
    /// Axis and pivot in `fixed`'s own frame.
    axis: DVec3,
    point: DVec3,
    /// Degrees turned to straighten it.
    angle: f64,
    /// The pieces turned, for when the chunk can no longer be told apart (a loop).
    ids: Vec<Id>,
}

fn turn_about(axis: DVec3, degrees: f64) -> DMat3 {
    DMat3::from_axis_angle(axis.normalize(), degrees.to_radians())
}

impl Engine {
    /// The line holding a file's unbend record, if its hinges are straightened.
    /// The model as LDraw with every straightened file bent back, for writing out: the
    /// straight hinges are only a preview for editing. The model itself is left as it is.
    pub fn bent_bytes(&self) -> Result<Vec<u8>> {
        let files: Vec<usize> = (0..self.model.doc.files.len()).filter(|&f| self.unbent_line(f).is_some()).collect();
        if files.is_empty() {
            return Ok(self.model.doc.to_bytes());
        }
        let mut copy = Engine::from_model(self.lib.clone(), self.model.clone());
        for file in files {
            copy.rebend(file)?;
            for id in copy.model.parts.keys().copied().collect::<Vec<_>>() {
                copy.model.write_part(id);
            }
        }
        Ok(copy.model.doc.to_bytes())
    }
    pub fn unbent_line(&self, file: usize) -> Option<usize> {
        self.model.doc.files.get(file)?.lines.iter().position(|l| l.text.starts_with(TAG))
    }

    fn turn_parts(&mut self, ids: &BTreeSet<Id>, axis: DVec3, angle: f64, pivot: DVec3) {
        let r = turn_about(axis, angle);
        for id in ids {
            if let Some(p) = self.model.parts.get_mut(id) {
                p.pos = r * (p.pos - pivot) + pivot;
                let rot = r * p.rot;
                p.rot = if square(&rot) { snap(rot) } else { rot };
            }
        }
    }

    /// Straighten every hinge in `file`. Returns the pieces turned.
    pub(crate) fn unbend(&mut self, file: usize) -> Result<Vec<Id>> {
        if self.unbent_line(file).is_some() {
            return Err("the hinges here are already straight; bend them back first".into());
        }
        let graph = connectors::analyze(&self.model, file)?.graph;
        let inside: BTreeSet<Id> = self.model.parts.values().filter(|p| p.file == file).map(|p| p.id).collect();
        // Chunks: pieces held together by anything but a joint with a default pose.
        let mut chunk: BTreeMap<Id, Id> = inside.iter().map(|&id| (id, id)).collect();
        fn root(chunk: &mut BTreeMap<Id, Id>, mut x: Id) -> Id {
            while chunk[&x] != x {
                let up = chunk[&chunk[&x]];
                chunk.insert(x, up);
                x = up;
            }
            x
        }
        let bends: Vec<_> = graph
            .joints
            .iter()
            .filter(|j| inside.contains(&j.a) && inside.contains(&j.b))
            .collect();
        for j in bends.iter().filter(|j| j.rest.is_none()) {
            let (a, b) = (root(&mut chunk, j.a), root(&mut chunk, j.b));
            if a != b {
                chunk.insert(a.max(b), a.min(b));
            }
        }
        let mut members: BTreeMap<Id, BTreeSet<Id>> = BTreeMap::new();
        for &id in &inside {
            let r = root(&mut chunk, id);
            members.entry(r).or_default().insert(id);
        }
        let hinges: Vec<_> = bends.iter().filter(|j| j.rest.is_some()).collect();
        if hinges.is_empty() {
            return Err("no bent hinges to straighten here".into());
        }
        // The hinge tree, from the biggest chunk outward.
        let Some(start) = members.iter().max_by_key(|(r, m)| (m.len(), std::cmp::Reverse(**r))).map(|(r, _)| *r) else {
            return Ok(vec![]);
        };
        let mut depth = BTreeMap::from([(start, 0usize)]);
        let mut children: BTreeMap<Id, Vec<Id>> = BTreeMap::new();
        let mut edges = Vec::new(); // (depth, child chunk, joint)
        let mut queue = VecDeque::from([start]);
        while let Some(c) = queue.pop_front() {
            for j in &hinges {
                let (ra, rb) = (root(&mut chunk, j.a), root(&mut chunk, j.b));
                let child = if ra == c { rb } else if rb == c { ra } else { continue };
                if depth.contains_key(&child) {
                    continue; // a loop: that hinge stays as it is
                }
                depth.insert(child, depth[&c] + 1);
                children.entry(c).or_default().push(child);
                edges.push((depth[&child], child, *j));
                queue.push_back(child);
            }
        }
        // Leaves first, so each turn's pivot is still where the analysis found it.
        edges.sort_by_key(|(d, child, _)| (std::cmp::Reverse(*d), *child));
        let mut turns = Vec::new();
        let mut changed = BTreeSet::new();
        for (_, child, j) in edges {
            let rest = j.rest.as_ref().unwrap();
            let mut ids = BTreeSet::new();
            let mut stack = vec![child];
            while let Some(c) = stack.pop() {
                ids.extend(members[&c].iter().copied());
                stack.extend(children.get(&c).into_iter().flatten().copied());
            }
            // The rest turn moves b; turning a's side instead goes the other way.
            let (moving, fixed, angle) = if ids.contains(&j.b) { (j.b, j.a, rest.angle) } else { (j.a, j.b, -rest.angle) };
            let f = &self.model.parts[&fixed];
            let (fr, fp) = (f.rot, f.pos);
            turns.push(Turn {
                moving,
                fixed,
                axis: fr.transpose() * rest.axis,
                point: fr.transpose() * (j.point - fp),
                angle,
                ids: ids.iter().copied().collect(),
            });
            self.turn_parts(&ids, rest.axis, angle, j.point);
            changed.extend(ids);
        }
        let record = serde_json::to_string(&turns).map_err(|e| e.to_string())?;
        let eol = self.model.doc.eol;
        self.model.append(file, Line::new(&format!("{TAG}{record}"), eol))?;
        Ok(changed.into_iter().collect())
    }

    /// Bend back the hinges [`Engine::unbend`] straightened, with any pieces added since.
    pub(crate) fn rebend(&mut self, file: usize) -> Result<Vec<Id>> {
        let at = self.unbent_line(file).ok_or("the hinges here are not straightened")?;
        let turns: Vec<Turn> = serde_json::from_str(&self.model.doc.files[file].lines[at].text[TAG.len()..])
            .map_err(|e| format!("unreadable unbend record: {e}"))?;
        let graph = connectors::analyze(&self.model, file)?.graph;
        let mut adjacent: BTreeMap<Id, Vec<Id>> = BTreeMap::new();
        for j in &graph.joints {
            adjacent.entry(j.a).or_default().push(j.b);
            adjacent.entry(j.b).or_default().push(j.a);
        }
        let mut changed = BTreeSet::new();
        let mut lost = 0;
        for t in turns.iter().rev() {
            let Some(f) = self.model.parts.get(&t.fixed).filter(|p| p.file == file) else {
                lost += 1;
                continue;
            };
            let (axis, pivot) = (f.rot * t.axis, f.rot * t.point + f.pos);
            // Everything now connected to the turned side, not across this hinge.
            let mut ids = BTreeSet::from([t.moving]);
            let mut queue = VecDeque::from([t.moving]);
            let mut looped = !self.model.parts.contains_key(&t.moving);
            while let Some(a) = queue.pop_front() {
                for &b in adjacent.get(&a).into_iter().flatten() {
                    if (a == t.moving && b == t.fixed) || (a == t.fixed && b == t.moving) {
                        continue;
                    }
                    if b == t.fixed {
                        looped = true;
                    }
                    if ids.insert(b) {
                        queue.push_back(b);
                    }
                }
            }
            if looped {
                ids = t.ids.iter().copied().filter(|id| self.model.parts.contains_key(id)).collect();
            }
            self.turn_parts(&ids, axis, -t.angle, pivot);
            changed.extend(ids);
        }
        let at = self.unbent_line(file).unwrap();
        self.model.remove_line(file, at);
        if lost > 0 && changed.is_empty() {
            return Err("the pieces the hinges hang from are gone; nothing to bend back".into());
        }
        Ok(changed.into_iter().collect())
    }
}
