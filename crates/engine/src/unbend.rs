//! Straighten every hinge in a model file for a while, to make placing pieces easier, then
//! bend them back.
//!
//! Unbending squares up every piece that sits at an angle on something it can turn on (a
//! hinge, clip, single stud, axle or ball), from the leaves of the joint tree inward, to the
//! nearest quarter turn from the piece it hangs from; a turn that would make pieces run into
//! each other is left out. How to undo each turn is kept in the file as a
//! `0 !SUPERBRICK UNBENT` line, relative to the piece the chunk hangs from, so the model can be saved and reopened while straight and
//! bending back still works. Bending back finds each chunk again from the connections, so
//! pieces added to a chunk while it was straight fold back with it.
//!
//! Only the file's own pieces are checked: in a subbuild, clashes with the main model or other
//! subbuilds while straight don't count.

use crate::{connectors, flatten::{cube_turns, snap, square}, joints::{Joint, Motion}, Engine, Id, Result};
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
    /// Every joint between the turned pieces and the rest when it was straightened: this one,
    /// and others that turn about the same axis (two hinges side by side). Older records lack it.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    cut: Vec<(Id, Id)>,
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

    /// Straighten every joint in `file` that turns (hinge, clip, single stud, axle, ball) so the
    /// piece on it sits square to the piece it hangs from, at the nearest quarter turn. A turn
    /// that would make the file's own pieces run into each other is left out. Returns the
    /// pieces turned, how many joints were squared up and how many were left out.
    pub(crate) fn unbend(&mut self, file: usize) -> Result<(Vec<Id>, usize, usize)> {
        if self.unbent_line(file).is_some() {
            return Err("the hinges here are already straight; bend them back first".into());
        }
        let graph = connectors::analyze(&self.model, file)?.graph;
        let inside: BTreeSet<Id> = self.model.parts.values().filter(|p| p.file == file).map(|p| p.id).collect();
        // How to square up each joint that turns, turning its `b` side about its point.
        let bends: Vec<(&Joint, DVec3, f64)> = graph
            .joints
            .iter()
            .filter(|j| inside.contains(&j.a) && inside.contains(&j.b))
            .filter_map(|j| {
                let (a, b) = (&self.model.parts[&j.a], &self.model.parts[&j.b]);
                square_turn(&j.motion, a.rot, b.rot).map(|(axis, angle)| (j, axis, angle))
            })
            .collect();
        if bends.is_empty() {
            return Err("nothing here sits at an angle on a hinge, clip, stud, axle or ball".into());
        }
        // Chunks: pieces held together by anything but a joint to square up.
        let mut chunk: BTreeMap<Id, Id> = inside.iter().map(|&id| (id, id)).collect();
        fn root(chunk: &mut BTreeMap<Id, Id>, mut x: Id) -> Id {
            while chunk[&x] != x {
                let up = chunk[&chunk[&x]];
                chunk.insert(x, up);
                x = up;
            }
            x
        }
        let turning: BTreeSet<u64> = bends.iter().map(|(j, ..)| j.id).collect();
        for j in graph.joints.iter().filter(|j| !turning.contains(&j.id)) {
            if !(inside.contains(&j.a) && inside.contains(&j.b)) {
                continue;
            }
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
        // The joint tree, from the biggest chunk outward; pieces not connected to it make trees
        // of their own, each from its biggest chunk.
        let mut by_size: Vec<Id> = members.keys().copied().collect();
        // Between chunks the same size, keep the one that already sits square.
        let squares = |r: &Id| members[r].iter().filter(|id| square(&self.model.parts[*id].rot)).count();
        by_size.sort_by_key(|r| (std::cmp::Reverse(members[r].len()), std::cmp::Reverse(squares(r)), *r));
        let mut depth: BTreeMap<Id, usize> = BTreeMap::new();
        let mut children: BTreeMap<Id, Vec<Id>> = BTreeMap::new();
        let mut edges = Vec::new(); // (depth, child chunk, joint, axis, angle)
        for start in by_size {
            if depth.contains_key(&start) {
                continue;
            }
            depth.insert(start, 0);
            let mut queue = VecDeque::from([start]);
            while let Some(c) = queue.pop_front() {
                for &(j, axis, angle) in &bends {
                    let (ra, rb) = (root(&mut chunk, j.a), root(&mut chunk, j.b));
                    let child = if ra == c { rb } else if rb == c { ra } else { continue };
                    if depth.contains_key(&child) {
                        continue; // a loop: that joint stays as it is
                    }
                    depth.insert(child, depth[&c] + 1);
                    children.entry(c).or_default().push(child);
                    edges.push((depth[&child], child, j, axis, angle));
                    queue.push_back(child);
                }
            }
        }
        // Leaves first, so each turn's pivot is still where the analysis found it.
        edges.sort_by_key(|(d, child, ..)| (std::cmp::Reverse(*d), *child));
        let mut turns = Vec::new();
        for (_, child, j, axis, angle) in edges {
            let mut ids = BTreeSet::new();
            let mut stack = vec![child];
            while let Some(c) = stack.pop() {
                ids.extend(members[&c].iter().copied());
                stack.extend(children.get(&c).into_iter().flatten().copied());
            }
            // The turn squares b up; turning a's side instead goes the other way.
            let (moving, fixed, angle) = if ids.contains(&j.b) { (j.b, j.a, angle) } else { (j.a, j.b, -angle) };
            let cut: BTreeSet<(Id, Id)> = graph
                .joints
                .iter()
                .filter(|j| inside.contains(&j.a) && inside.contains(&j.b) && ids.contains(&j.a) != ids.contains(&j.b))
                .map(|j| (j.a.min(j.b), j.a.max(j.b)))
                .collect();
            let f = &self.model.parts[&fixed];
            turns.push(Turn {
                moving,
                fixed,
                axis: f.rot.transpose() * axis,
                point: f.rot.transpose() * (j.point - f.pos),
                angle,
                ids: ids.into_iter().collect(),
                cut: cut.into_iter().collect(),
            });
        }
        // Leave out the turns that make pieces run into each other, the smallest chunk first,
        // until the rest go together.
        let before: BTreeMap<Id, (DVec3, DMat3)> =
            inside.iter().map(|id| (*id, (self.model.parts[id].pos, self.model.parts[id].rot))).collect();
        let already = self.own_clashes(file)?;
        let planned = turns.len();
        loop {
            for t in &turns {
                let f = &self.model.parts[&t.fixed];
                let (axis, pivot) = (f.rot * t.axis, f.rot * t.point + f.pos);
                self.turn_parts(&t.ids.iter().copied().collect(), axis, t.angle, pivot);
            }
            let clashing: BTreeSet<Id> =
                self.own_clashes(file)?.difference(&already).flat_map(|&(a, b)| [a, b]).collect();
            if clashing.is_empty() {
                break;
            }
            for (id, (pos, rot)) in &before {
                let p = self.model.parts.get_mut(id).unwrap();
                (p.pos, p.rot) = (*pos, *rot);
            }
            let drop: BTreeSet<usize> = clashing
                .iter()
                .filter_map(|id| {
                    (0..turns.len()).filter(|&k| turns[k].ids.contains(id)).min_by_key(|&k| turns[k].ids.len())
                })
                .collect();
            if drop.is_empty() {
                return Err("straightening would make this model's own pieces run into each other".into());
            }
            turns = turns.into_iter().enumerate().filter(|(k, _)| !drop.contains(k)).map(|(_, t)| t).collect();
            if turns.is_empty() {
                return Err("every joint here would run into other pieces of this model if squared up".into());
            }
        }
        let changed: BTreeSet<Id> = turns.iter().flat_map(|t| t.ids.iter().copied()).collect();
        let squared = turns.len();
        let record = serde_json::to_string(&turns).map_err(|e| e.to_string())?;
        let eol = self.model.doc.eol;
        self.model.append(file, Line::new(&format!("{TAG}{record}"), eol))?;
        Ok((changed.into_iter().collect(), squared, planned - squared))
    }

    /// Pairs of `file`'s own pieces that run into each other, looking at the file on its own.
    fn own_clashes(&self, file: usize) -> Result<BTreeSet<(Id, Id)>> {
        let flat = self.model.flat(file);
        let by_line: BTreeMap<usize, Id> =
            self.model.parts.values().filter(|p| p.file == file).map(|p| (p.line, p.id)).collect();
        let report = crate::checker::check(&self.model, file)?;
        Ok(report
            .hits()
            .filter(|(_, _, h)| h.kind == "collision")
            .filter_map(|(a, b, _)| {
                let (a, b) = (by_line.get(&flat.get(a)?.root_line)?, by_line.get(&flat.get(b)?.root_line)?);
                (a != b).then(|| (*a.min(b), *a.max(b)))
            })
            .collect())
    }

    /// Bend back the hinges [`Engine::unbend`] straightened, with any pieces added since.
    /// This always puts the real pose back; pieces that now run into each other in this file
    /// come back as warnings. Returns the pieces turned and the warnings.
    pub(crate) fn rebend(&mut self, file: usize) -> Result<(Vec<Id>, Vec<String>)> {
        let at = self.unbent_line(file).ok_or("the hinges here are not straightened")?;
        let turns: Vec<Turn> = serde_json::from_str(&self.model.doc.files[file].lines[at].text[TAG.len()..])
            .map_err(|e| format!("unreadable unbend record: {e}"))?;
        let graph = connectors::analyze(&self.model, file)?.graph;
        let already = self.own_clashes(file)?;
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
            // Everything now joined to the turned side, without crossing the joints that were cut
            // when it was straightened (this hinge, and any other on the same axis): pieces
            // clipped on while straight come along.
            let mut cut: BTreeSet<(Id, Id)> = t.cut.iter().copied().collect();
            cut.insert((t.moving.min(t.fixed), t.moving.max(t.fixed)));
            let mut ids = BTreeSet::from([t.moving]);
            let mut queue = VecDeque::from([t.moving]);
            let mut looped = !self.model.parts.contains_key(&t.moving);
            while let Some(a) = queue.pop_front() {
                for &b in adjacent.get(&a).into_iter().flatten() {
                    if cut.contains(&(a.min(b), a.max(b))) {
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
                // Something put on since joins the turned side to the fixed one: take the pieces
                // turned when it was straightened.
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
        let warnings = self
            .own_clashes(file)?
            .difference(&already)
            .map(|(a, b)| {
                let name = |id: &Id| self.model.parts.get(id).map_or(String::new(), |p| p.name.trim_end_matches(".dat").to_string());
                format!("bent back, {} #{a} now runs into {} #{b}", name(a), name(b))
            })
            .collect();
        Ok((changed.into_iter().collect(), warnings))
    }
}

/// How to turn a joint's `b` piece (turned `b`) about the joint so it sits square to its `a`
/// piece (turned `a`): world axis and degrees, or `None` when it already does or can't.
/// A hinge, clip, single stud or axle turns about its axis to the nearest quarter turn; a ball
/// to the nearest square pose within 60 degrees.
fn square_turn(motion: &Motion, a: DMat3, b: DMat3) -> Option<(DVec3, f64)> {
    let rel = a.transpose() * b;
    if square(&rel) {
        return None;
    }
    let (axis, angle) = match motion {
        Motion::Revolute { axis } | Motion::Cylindrical { axis } => {
            // The axis in a's frame, which a hinge has along one of a's axes.
            let v = a.transpose() * *axis;
            let i = (0..3).max_by(|&x, &y| v[x].abs().total_cmp(&v[y].abs()))?;
            if v[i].abs() < 0.999 {
                return None;
            }
            let mut u = DVec3::ZERO;
            u[i] = v[i].signum();
            let mut p = DVec3::ZERO;
            p[(i + 1) % 3] = 1.0;
            let q = u.cross(p);
            let c = (0..3).map(|k| rel.col(k)).find(|c| c.dot(u).abs() < 0.99)?;
            let alpha = c.dot(q).atan2(c.dot(p)).to_degrees();
            let theta = (alpha / 90.0).round() * 90.0 - alpha;
            if !square(&(turn_about(u, theta) * rel)) {
                return None;
            }
            (a * u, theta)
        }
        Motion::Ball { .. } => {
            let s = cube_turns().into_iter().max_by(|x, y| {
                let fit = |m: &DMat3| (0..3).map(|k| m.col(k).dot(rel.col(k))).sum::<f64>();
                fit(x).total_cmp(&fit(y))
            })?;
            let (axis, radians) = glam::DQuat::from_mat3(&(a * s * rel.transpose() * a.transpose())).to_axis_angle();
            if radians.to_degrees() > 60.0 {
                return None;
            }
            (axis, radians.to_degrees())
        }
        _ => return None,
    };
    (angle.abs() > 0.05).then_some((axis, angle))
}
