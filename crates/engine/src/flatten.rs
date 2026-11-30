//! Turning a subbuild so most of its pieces sit square to the axes, studs up.
//!
//! A subbuild made from pieces that sit at an angle in the model (a roof tilted on hinges, a
//! cap on a click joint) keeps that angle inside its own file, which makes it awkward to edit:
//! nothing lines up with the grid. [`Model::flat_frame`] finds the turn (and a small shift)
//! that puts the largest group of pieces sharing one orientation square to the axes, and
//! [`Engine::reframe_subbuild`] applies it to the subbuild's contents while turning every
//! instance the other way, so the model looks exactly as before.

use crate::{Engine, Id, Model, Result};
use glam::{DMat3, DVec3};
use ldraw::FileKind;

/// Entries this close to 0 or ±1 count as square.
const SQUARE_TOL: f64 = 1e-3;

/// Whether a rotation maps the axes onto the axes (a signed permutation).
pub fn square(r: &DMat3) -> bool {
    r.to_cols_array()
        .iter()
        .all(|v| v.abs() < SQUARE_TOL || (v.abs() - 1.0).abs() < SQUARE_TOL)
}

/// Round a nearly square rotation to an exact one; leave any other rotation alone.
pub(crate) fn snap(r: DMat3) -> DMat3 {
    if square(&r) {
        DMat3::from_cols_array(&r.to_cols_array().map(f64::round))
    } else {
        r
    }
}

/// The 24 turns that map the axes onto themselves.
pub(crate) fn cube_turns() -> Vec<DMat3> {
    let axes = [DVec3::X, DVec3::Y, DVec3::Z, DVec3::NEG_X, DVec3::NEG_Y, DVec3::NEG_Z];
    let mut out = Vec::new();
    for &x in &axes {
        for &y in &axes {
            if x.dot(y).abs() > 0.5 {
                continue;
            }
            out.push(DMat3::from_cols(x, y, x.cross(y)));
        }
    }
    out
}

/// The axis a nearly axis-aligned direction points along.
fn nearest_axis(v: DVec3) -> DVec3 {
    let a = v.abs();
    if a.x >= a.y && a.x >= a.z {
        DVec3::X * v.x.signum()
    } else if a.y >= a.z {
        DVec3::Y * v.y.signum()
    } else {
        DVec3::Z * v.z.signum()
    }
}

/// `v` wrapped into `[-step/2, step/2)`.
fn wrap(v: f64, step: f64) -> f64 {
    v - (v / step).round() * step
}

fn median(mut v: Vec<f64>) -> f64 {
    v.sort_by(f64::total_cmp);
    v[v.len() / 2]
}

impl Model {
    /// The turn and shift that put most of a subbuild's pieces square to the axes, standing as a
    /// copy of it stands in the model (or studs up when it is not placed anywhere), as `(rot, offset)` for [`Cmd::ReframeSubbuild`](crate::Cmd::ReframeSubbuild).
    /// None for the main model, or when most pieces already sit square.
    pub fn flat_frame(&self, file: usize) -> Option<(DMat3, DVec3)> {
        let f = self.doc.files.get(file)?;
        if f.kind != FileKind::Model || self.doc.main_index() == Some(file) {
            return None;
        }
        let parts: Vec<_> = self.parts.values().filter(|p| p.file == file).collect();
        // Group the pieces by orientation: two share one when they differ by a square turn.
        let mut groups: Vec<(DMat3, Vec<DMat3>)> = Vec::new();
        for p in &parts {
            match groups.iter_mut().find(|(r, _)| square(&(r.transpose() * p.rot))) {
                Some((_, members)) => members.push(p.rot),
                None => groups.push((p.rot, vec![p.rot])),
            }
        }
        let aligned = parts.iter().filter(|p| square(&p.rot)).count();
        let (r, members) = groups.iter().max_by_key(|(_, m)| m.len())?;
        if square(r) || members.len() <= aligned {
            return None;
        }
        let trace = |m: &DMat3| m.x_axis.x + m.y_axis.y + m.z_axis.z;
        // Where the subbuild stands in the model, keep it standing that way and only take the
        // tilt out: of the square turns, the one closest to how a copy is turned in the model.
        // (Going by studs instead lays a SNOT-built head on its back.)
        if let Some(world) = self.world_turn(file) {
            let rot = cube_turns()
                .into_iter()
                .map(|t| t * r.transpose())
                .max_by(|a, b| trace(&(*a * world.transpose())).total_cmp(&trace(&(*b * world.transpose()))))?;
            return Some((rot, self.grid_offset(&parts, r, rot)));
        }
        // Not placed anywhere: turn the way most of the group's studs point (local -y of each
        // piece), in the group's frame, to point up.
        let mut ups: Vec<(DVec3, usize)> = Vec::new();
        for m in members {
            let up = nearest_axis(r.transpose() * *m * DVec3::NEG_Y);
            match ups.iter_mut().find(|(a, _)| a.distance(up) < 1e-6) {
                Some((_, n)) => *n += 1,
                None => ups.push((up, 1)),
            }
        }
        let up = ups.iter().max_by_key(|(_, n)| *n).map(|(a, _)| *a)?;
        // Of the four turns that point those studs up, take the one closest to no turn at all,
        // so the subbuild does not spin around more than it has to.
        let rot = cube_turns()
            .into_iter()
            .filter(|t| (*t * up).distance(DVec3::NEG_Y) < 1e-6)
            .map(|t| t * r.transpose())
            .max_by(|a, b| trace(a).total_cmp(&trace(b)))?;
        Some((rot, self.grid_offset(&parts, r, rot)))
    }

    /// How a copy of `file` is turned in the main model, through any subbuilds it sits in.
    fn world_turn(&self, file: usize) -> Option<DMat3> {
        let main = self.doc.main_index()?;
        let (mut at, mut turn) = (file, DMat3::IDENTITY);
        for _ in 0..16 {
            if at == main {
                return Some(turn);
            }
            let copy = self.parts.values().filter(|p| self.doc.file_index(&p.name) == Some(at)).min_by_key(|p| p.id)?;
            turn = copy.rot * turn;
            at = copy.file;
        }
        None
    }

    /// Shift that puts the group's origins on the brick grid once turned by `rot`:
    /// 10 LDU across, 8 LDU (a plate) up.
    fn grid_offset(&self, parts: &[&crate::Part], r: &DMat3, rot: DMat3) -> DVec3 {
        let turned: Vec<DVec3> = parts
            .iter()
            .filter(|p| square(&(r.transpose() * p.rot)))
            .map(|p| rot * p.pos)
            .collect();
        -DVec3::new(
            median(turned.iter().map(|p| wrap(p.x, 10.0)).collect()),
            median(turned.iter().map(|p| wrap(p.y, 8.0)).collect()),
            median(turned.iter().map(|p| wrap(p.z, 10.0)).collect()),
        )
    }
}

impl Engine {
    /// Turn a subbuild's contents by `rot` and shift them by `offset`, and turn every instance
    /// of it the other way, so nothing moves in the model. Returns the parts rewritten.
    pub(crate) fn reframe_subbuild(&mut self, file: usize, rot: DMat3, offset: DVec3) -> Result<Vec<Id>> {
        let doc = &self.model.doc;
        let f = doc.files.get(file).ok_or("unknown subbuild")?;
        if f.kind != FileKind::Model || doc.main_index() == Some(file) {
            return Err("only subbuilds can be turned".into());
        }
        let orthonormal = (rot.transpose() * rot).abs_diff_eq(DMat3::IDENTITY, 1e-6);
        if !rot.is_finite() || !offset.is_finite() || !orthonormal || (rot.determinant() - 1.0).abs() > 1e-6 {
            return Err("invalid turn".into());
        }
        let inside: Vec<Id> = self.model.parts.values().filter(|p| p.file == file).map(|p| p.id).collect();
        let users: Vec<Id> = self
            .model
            .parts
            .values()
            .filter(|p| doc.file_index(&p.name) == Some(file))
            .map(|p| p.id)
            .collect();
        for id in &inside {
            let p = self.model.parts.get_mut(id).unwrap();
            p.pos = rot * p.pos + offset;
            p.rot = snap(rot * p.rot);
        }
        // World = R·local + t. With local' = Q·local + s, keep the world with
        // R' = R·Qᵀ and t' = t − R'·s.
        for id in &users {
            let p = self.model.parts.get_mut(id).unwrap();
            p.rot = snap(p.rot * rot.transpose());
            p.pos -= p.rot * offset;
        }
        Ok(inside.into_iter().chain(users).collect())
    }
}
