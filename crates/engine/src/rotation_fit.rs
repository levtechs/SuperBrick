//! Small, deterministic reseating after an ordinary rotation. Articulated joints
//! use their own constraints and never pass through this search.
use crate::{Engine, Part, Result};
use glam::DVec3;
use physics::Body;
use std::time::Duration;

/// How long a replayed draft without a recorded fit may search (the nearest offsets first)
/// before it keeps the plain rotation.
const LEGACY_REPLAY_BUDGET: Duration = Duration::from_secs(1);
/// Exact face-to-face offsets kept per axis besides the 2-LDU grid (the nearest ones).
const MAX_FACE_OFFSETS: usize = 32;
/// How long a live fitted rotation may search before it is refused.
const LIVE_SEARCH_BUDGET: Duration = Duration::from_secs(8);

#[derive(Clone)]
pub(crate) struct Record {
    revision: u64,
    before: Vec<Part>,
    after: Vec<Part>,
    axis: DVec3,
    angle: f64,
}

impl Engine {
    pub(crate) fn fit_rotation(
        &mut self,
        before: Vec<Part>,
        axis: DVec3,
        angle: f64,
    ) -> Result<()> {
        if before.is_empty() {
            return Ok(());
        }
        // Replaying a draft: settle exactly where the proposal settled, without searching. A
        // draft recorded before offsets were kept (no entry) gets a short search instead.
        let replaying = self.replay.is_some();
        let recorded = self.replay_fits.as_mut().and_then(|q| q.pop_front());
        if let Some(Some(delta)) = recorded {
            let delta = DVec3::from_array(delta);
            for p in &before {
                self.model.parts.get_mut(&p.id).unwrap().pos += delta;
                self.model.write_part(p.id);
            }
            self.remember_rotation(before, axis, angle);
            return Ok(());
        }
        let inverse = self
            .last_rotation
            .as_ref()
            .filter(|last| {
                last.revision == self.revision
                    && (last.axis * last.angle + axis * angle).length() < 1e-8
                    && last.after.len() == before.len()
                    && before.iter().all(|p| {
                        last.after
                            .iter()
                            .any(|q| p.id == q.id && p.pos == q.pos && p.rot == q.rot)
                    })
            })
            .map(|last| last.before.clone());
        if let Some(restore) = inverse {
            for p in restore {
                let current = self.model.parts.get_mut(&p.id).unwrap();
                current.pos = p.pos;
                current.rot = p.rot;
                self.model.write_part(p.id);
            }
            self.remember_rotation(before, axis, angle);
            self.record_fit(None);
            return Ok(());
        }
        let file = before[0].file;
        if before.iter().any(|p| p.file != file) {
            self.record_fit(Some(DVec3::ZERO));
            return Ok(());
        }
        let lines = before
            .iter()
            .map(|p| p.line)
            .collect::<std::collections::HashSet<_>>();
        let original_flat = {
            let mut model = self.model.clone();
            for p in &before {
                model.parts.insert(p.id, p.clone());
                model.write_part(p.id);
            }
            model.flat(file)
        };
        for p in &before {
            self.model.write_part(p.id);
        }
        let flat = self.model.flat(file);
        let mut moving = Vec::new();
        let mut fixed = Vec::new();
        let mut original = Vec::new();
        for p in &flat {
            let shape = self
                .validator
                .shape(&self.lib, &p.name)
                .ok_or_else(|| format!("Cannot check rotation geometry for {}", p.name))?;
            let body = Body::new(shape, p.rot, p.pos);
            if lines.contains(&p.root_line) {
                moving.push(body);
            } else {
                fixed.push(body);
            }
        }
        for p in original_flat
            .iter()
            .filter(|p| lines.contains(&p.root_line))
        {
            original.push(Body::new(
                self.validator
                    .shape(&self.lib, &p.name)
                    .ok_or_else(|| format!("Cannot check rotation geometry for {}", p.name))?,
                p.rot,
                p.pos,
            ));
        }
        fixed.retain(|b| {
            moving.iter().any(|a| {
                (a.fhi + DVec3::splat(21.0)).cmpge(b.flo).all()
                    && (b.fhi + DVec3::splat(21.0)).cmpge(a.flo).all()
            })
        });
        // One stud of local reseating, on a fine 2-LDU grid. Add exact box-face
        // offsets as well, so ordinary flush arrangements need not land on it.
        let mut faces = [Vec::new(), Vec::new(), Vec::new()];
        for a in &moving {
            for b in &fixed {
                for k in 0..3 {
                    for v in [b.fhi[k] - a.flo[k], b.flo[k] - a.fhi[k]] {
                        if v.abs() <= 20.0 {
                            faces[k].push(v);
                        }
                    }
                }
            }
        }
        // Tilted parts make nearly every face offset distinct, and the search space is their
        // product: keep only the nearest few per axis, or building and sorting it takes minutes.
        let mut axes = [Vec::new(), Vec::new(), Vec::new()];
        for (a, mut f) in axes.iter_mut().zip(faces) {
            f.sort_by(|x, y| x.abs().total_cmp(&y.abs()).then(x.total_cmp(y)));
            f.dedup_by(|a, b| (*a - *b).abs() < 1e-6);
            f.truncate(MAX_FACE_OFFSETS);
            a.extend((-10..=10).map(|v| v as f64 * 2.0));
            a.extend(f);
            a.sort_by(f64::total_cmp);
            a.dedup_by(|a, b| (*a - *b).abs() < 1e-6);
        }
        let mut offsets = Vec::new();
        for &x in &axes[0] {
            for &y in &axes[1] {
                for &z in &axes[2] {
                    let d = DVec3::new(x, y, z);
                    if d.length_squared() <= 400.000001 {
                        offsets.push(d);
                    }
                }
            }
        }
        offsets.sort_unstable_by(|a, b| {
            a.length_squared()
                .total_cmp(&b.length_squared())
                .then(a.x.total_cmp(&b.x))
                .then(a.y.total_cmp(&b.y))
                .then(a.z.total_cmp(&b.z))
        });
        // A live search gives up after a few seconds rather than holding the caller for minutes
        // when nothing fits. A replayed old draft searches for a second at most, then keeps the
        // plain rotation and leaves the verdict to the chain's collision check.
        let started = std::time::Instant::now();
        let budget = if replaying { LEGACY_REPLAY_BUDGET } else { LIVE_SEARCH_BUDGET };
        let mut timed_out = false;
        let found = offsets
            .into_iter()
            .take_while(|_| {
                timed_out = started.elapsed() > budget;
                !timed_out
            })
            .find(|delta| {
                let bodies = moving
                    .iter()
                    .map(|a| Body::new(a.shape.clone(), a.r, a.t + *delta))
                    .collect::<Vec<_>>();
                if bodies
                    .iter()
                    .any(|a| fixed.iter().any(|b| !physics::fast_legal(a, b)))
                {
                    return false;
                }
                // Exact shape occupancy/contact, not merely overlapping bounding boxes.
                bodies.iter().any(|a| {
                    original.iter().any(|b| {
                        physics::relation(a, b, true)
                            .is_some_and(|r| r.contact || r.raw_overlap > 0.0)
                    })
                })
            });
        let solution = match found {
            Some(delta) => delta,
            None if replaying => DVec3::ZERO,
            None if timed_out => {
                return Err("No collision-free rotation found near the original placement (search took too long); try a smaller angle or move the parts clear first".into());
            }
            None => {
                return Err("No collision-free rotation touching the original placement within one stud".into());
            }
        };
        for p in &before {
            self.model.parts.get_mut(&p.id).unwrap().pos += solution;
            self.model.write_part(p.id);
        }
        self.remember_rotation(before, axis, angle);
        self.record_fit(Some(solution));
        Ok(())
    }
    fn record_fit(&mut self, delta: Option<DVec3>) {
        if let Some(r) = &mut self.recorded_fits {
            r.push(delta.map(|d| d.to_array()));
        }
    }
    fn remember_rotation(&mut self, before: Vec<Part>, axis: DVec3, angle: f64) {
        let after = before
            .iter()
            .map(|p| self.model.parts[&p.id].clone())
            .collect();
        self.last_rotation = Some(Record {
            revision: self.revision + 1,
            before,
            after,
            axis,
            angle,
        });
    }
}
