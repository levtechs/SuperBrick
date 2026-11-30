//! The stud surface a selection sits on, so turning it can follow that surface.
//!
//! Turning a piece about the world's vertical only makes sense when its studs point up. A piece
//! clipped onto studs that face sideways or sit at an angle (on a hinged or tilted plate)
//! should turn about the stud axis it is mounted on, about a point of that stud grid, so it
//! slides around on the same studs.

use crate::{Engine, Id};
use glam::DVec3;
use physics::{Body, CONNECT_TOL};
use std::collections::HashSet;

/// Where a selection is held by studs: the stud direction, a pivot on the stud grid and the
/// two directions across the surface.
#[derive(Debug, Clone, Copy)]
pub struct StudSurface {
    /// The way the studs point (the world's analogue is up, `-y`).
    pub axis: DVec3,
    /// A stud centre or the middle of four studs, so a quarter turn lands on studs again.
    pub pivot: DVec3,
    /// The surface's two in-plane directions (the axes of the piece that holds the studs).
    pub across: [DVec3; 2],
}

impl Engine {
    /// The stud surface most of the selection's stud connections to other pieces share, or None
    /// when it is not held by studs. Pieces in the selection may be subbuild instances.
    pub fn stud_surface(&mut self, ids: &[Id]) -> Option<StudSurface> {
        let file = self.model.parts.get(ids.first()?)?.file;
        let mut lines = HashSet::new();
        for id in ids {
            let p = self.model.parts.get(id)?;
            if p.file != file {
                return None;
            }
            lines.insert(p.line);
        }
        let mut moving = Vec::new();
        let mut fixed = Vec::new();
        for p in self.model.flat(file) {
            let Some(shape) = self.validator.shape(&self.lib, &p.name) else {
                continue;
            };
            let body = Body::new(shape, p.rot, p.pos);
            if lines.contains(&p.root_line) {
                moving.push(body);
            } else {
                fixed.push(body);
            }
        }
        let near = |a: &Body, b: &Body| {
            (a.fhi + DVec3::splat(2.0)).cmpge(b.flo).all() && (b.fhi + DVec3::splat(2.0)).cmpge(a.flo).all()
        };
        // Every stud of one side seated in an anti-stud of the other: (stud centre, stud
        // direction, the fixed piece).
        let mut links: Vec<(DVec3, DVec3, usize)> = Vec::new();
        for a in &moving {
            for (k, b) in fixed.iter().enumerate().filter(|(_, b)| near(a, b)) {
                for (male, female, _) in [(a, b, ()), (b, a, ())] {
                    for (s, d) in male.studs.iter().zip(&male.sdir) {
                        if female
                            .anti
                            .iter()
                            .zip(&female.adir)
                            .any(|(x, xd)| s.distance(*x) < CONNECT_TOL && d.dot(*xd) < -0.9)
                        {
                            links.push((*s, *d, k));
                        }
                    }
                }
            }
        }
        // The stud direction most links share.
        let axis = links
            .iter()
            .map(|(_, d, _)| *d)
            .max_by_key(|d| links.iter().filter(|(_, e, _)| e.dot(*d) > 0.99).count())?
            .normalize();
        let group: Vec<_> = links.iter().filter(|(_, d, _)| d.dot(axis) > 0.99).collect();
        // The surface's grid follows the piece holding most of those studs.
        let holder = group
            .iter()
            .map(|(_, _, k)| *k)
            .max_by_key(|k| group.iter().filter(|(_, _, j)| j == k).count())?;
        let r = fixed[holder].r;
        let mut across = [r.x_axis, r.y_axis, r.z_axis].into_iter().filter(|c| c.dot(axis).abs() < 0.5);
        let (u, v) = (across.next()?, across.next()?);
        // Pivot at the stud centre or four-stud centre nearest the middle of the links.
        let base = group[0].0;
        let mid = group.iter().map(|(s, _, _)| *s).sum::<DVec3>() / group.len() as f64;
        let (a, b) = ((mid - base).dot(u), (mid - base).dot(v));
        let on_studs = |a: f64, b: f64| ((a / 20.0).round() * 20.0, (b / 20.0).round() * 20.0);
        let between = |a: f64, b: f64| (((a - 10.0) / 20.0).round() * 20.0 + 10.0, ((b - 10.0) / 20.0).round() * 20.0 + 10.0);
        let (p, q) = [on_studs(a, b), between(a, b)]
            .into_iter()
            .min_by(|x, y| ((x.0 - a).powi(2) + (x.1 - b).powi(2)).total_cmp(&((y.0 - a).powi(2) + (y.1 - b).powi(2))))?;
        Some(StudSurface { axis, pivot: base + u * p + v * q, across: [u, v] })
    }
}
