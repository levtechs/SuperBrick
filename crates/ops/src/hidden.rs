//! Which pieces of a build can't be seen from anywhere outside it.
//!
//! The build is drawn into part-id images from 2048 directions spread evenly over a
//! sphere. The views are orthographic, so every pixel is a straight ray coming in from
//! outside the model. A piece counts as seen when a 2×2 block of its pixels shows in some
//! view, that is through an opening at least `OPENING` (1 LDU, 0.4 mm) wide; single
//! pixels and one-pixel lines are cracks where two pieces' faces meet, or slits too thin
//! to see through. Transparent pieces don't block the view (what sits behind a window is
//! seen); they are tested themselves in a second pass with everything drawn.

use ldraw::{model::FlatPart, Library};
use render::{Camera, Panel, Rect, SceneOptions};

/// Views drawn around the model.
pub const DIRECTIONS: usize = 2048;
/// The narrowest opening (LDU) a piece counts as seen through: 1 LDU is 0.4 mm. Parts
/// leave real slits narrower than that (a tile's groove, a bracket's clearance), and
/// nobody sees a piece through those.
pub const OPENING: f32 = 1.0;
/// Largest view side in pixels; past it, big models are judged with wider openings.
const MAX_TILE: u32 = 2048;
/// Views drawn per id image (a 4×4 grid).
const BATCH: usize = 16;

/// Evenly spread (yaw, pitch) pairs in radians: a Fibonacci sphere, which never lands
/// exactly on a pole.
fn directions(n: usize) -> Vec<(f32, f32)> {
    let golden = std::f32::consts::PI * (3.0 - 5f32.sqrt());
    (0..n)
        .map(|i| {
            let y = 1.0 - 2.0 * (i as f32 + 0.5) / n as f32;
            (golden * i as f32, y.clamp(-1.0, 1.0).asin())
        })
        .collect()
}

/// For each piece of `flat`, whether no view from outside shows any of it.
/// `progress(done, total)` is called as the views are drawn.
pub fn hidden(lib: &Library, flat: &[FlatPart], progress: &dyn Fn(usize, usize)) -> Result<Vec<bool>, String> {
    hidden_with(lib, flat, DIRECTIONS, 0, progress)
}

/// `tile` is the view side in pixels; 0 picks it so that a 2×2 block is `OPENING` wide.
pub fn hidden_with(lib: &Library, flat: &[FlatPart], directions_n: usize, tile: u32, progress: &dyn Fn(usize, usize)) -> Result<Vec<bool>, String> {
    Ok(exposure(lib, flat, directions_n, tile, progress)?.into_iter().map(|a| a <= 0.0).collect())
}

/// For each piece, how much of it shows from outside: the area (LDU², summed over all
/// views) covered by 2×2 pixel blocks of it. Zero means no view shows it.
pub fn exposure(lib: &Library, flat: &[FlatPart], directions_n: usize, tile: u32, progress: &dyn Fn(usize, usize)) -> Result<Vec<f32>, String> {
    if flat.is_empty() {
        return Ok(Vec::new());
    }
    let svc = crate::shots::service()?;
    let opts = SceneOptions { edges: false, ..SceneOptions::default() };
    let (lo, hi) = svc.bounds(lib, flat, &opts);
    let target = (lo + hi) * 0.5;
    let radius = ((hi - lo).length() * 0.5).max(1.0);
    let fov_y = 30f32.to_radians();
    let half = radius * 1.03;
    let tile = if tile == 0 { ((4.0 * half / OPENING).ceil() as u32).clamp(256, MAX_TILE) } else { tile };
    let pixel = (2.0 * half / tile as f32).powi(2);
    let cameras: Vec<Camera> = directions(directions_n)
        .into_iter()
        .map(|(yaw, pitch)| Camera { target, yaw, pitch, dist: half / (fov_y * 0.5).tan(), fov_y, radius, ortho: true })
        .collect();
    let clear = |p: &FlatPart| lib.colors.by_code.get(&p.color.0).is_some_and(|c| c.alpha < 255);
    let opaque: Vec<usize> = (0..flat.len()).filter(|&i| !clear(&flat[i])).collect();
    let passes = if opaque.len() < flat.len() { 2 } else { 1 };
    let chunks = cameras.len().div_ceil(BATCH);
    let done = std::cell::Cell::new(0);
    let see = |parts: &[usize]| -> Result<Vec<f32>, String> {
        let sub: Vec<FlatPart> = parts.iter().map(|&i| flat[i].clone()).collect();
        let mut best = vec![0f32; sub.len()];
        let side = (BATCH as f32).sqrt().ceil() as u32;
        for chunk in cameras.chunks(BATCH) {
            progress(done.get(), passes * chunks);
            done.set(done.get() + 1);
            let panels: Vec<Panel> = chunk
                .iter()
                .enumerate()
                .map(|(k, c)| Panel {
                    camera: c.clone(),
                    rect: Rect::new((k as u32 % side) * tile, (k as u32 / side) * tile, tile, tile),
                })
                .collect();
            let ids = svc.render_ids(lib, &sub, &[], &panels, (side * tile, side * tile), &opts)?;
            for p in &panels {
                // A piece is seen where a 2×2 block of its pixels shows. Cracks where two
                // pieces' faces meet leak single pixels or one-pixel lines, never a block.
                let r = p.rect;
                let w = ids.width as usize;
                for y in r.y as usize..(r.y + r.h - 1) as usize {
                    for x in r.x as usize..(r.x + r.w - 1) as usize {
                        let id = ids.ids[y * w + x];
                        if id > 0 && ids.ids[y * w + x + 1] == id && ids.ids[(y + 1) * w + x] == id && ids.ids[(y + 1) * w + x + 1] == id {
                            if let Some(b) = best.get_mut(id as usize - 1) {
                                *b += pixel;
                            }
                        }
                    }
                }
            }
        }
        Ok(best)
    };
    let mut out = vec![0f32; flat.len()];
    for (k, a) in see(&opaque)?.into_iter().enumerate() {
        out[opaque[k]] = a;
    }
    if opaque.len() < flat.len() {
        let all: Vec<usize> = (0..flat.len()).collect();
        for (i, a) in see(&all)?.into_iter().enumerate() {
            if clear(&flat[i]) {
                out[i] = a;
            }
        }
    }
    progress(passes * chunks, passes * chunks);
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use glam::{DMat3, DVec3};

    fn part(name: &str, color: i32, at: [f64; 3]) -> FlatPart {
        FlatPart {
            name: name.into(),
            color: ldraw::Color(color),
            pos: DVec3::from_array(at),
            rot: DMat3::IDENTITY,
            step: 1,
            path: String::new(),
            src: (0, 0, 0),
            root_line: 0,
            ancestors: Vec::new(),
        }
    }

    #[test]
    fn directions_cover_both_poles_and_the_equator() {
        let d = directions(64);
        assert_eq!(d.len(), 64);
        assert!(d.iter().any(|&(_, p)| p > 1.3) && d.iter().any(|&(_, p)| p < -1.3));
        assert!(d.iter().any(|&(_, p)| p.abs() < 0.05));
    }

    /// A 1x1 brick shut in by eight 1x1 bricks and a plate above and below is hidden; the
    /// shell is not. Take one wall brick away and the middle one shows.
    #[test]
    fn a_brick_walled_in_on_every_side_is_hidden() {
        let Ok(lib) = Library::open_default() else {
            eprintln!("skipped: no LDraw library");
            return;
        };
        if let Err(e) = crate::shots::service() {
            eprintln!("skipped: no renderer ({e})");
            return;
        }
        // A 3x3 hollow: floor plate, walls of 1x1 bricks around the centre, roof plate.
        let mut flat = vec![part("3005.dat", 4, [0.0, 0.0, 0.0])];
        for x in [-20.0, 0.0, 20.0] {
            for z in [-20.0, 0.0, 20.0] {
                if x != 0.0 || z != 0.0 {
                    flat.push(part("3005.dat", 15, [x, 0.0, z]));
                }
            }
        }
        flat.push(part("3031.dat", 1, [10.0, -8.0, 10.0])); // 4x4 roof plate on the 3x3
        flat.push(part("3031.dat", 1, [10.0, 24.0, 10.0])); // 4x4 floor plate under it
        let hidden = hidden_with(&lib, &flat, 64, 160, &|_, _| {}).unwrap();
        assert!(hidden[0], "the brick in the middle is shut in");
        assert!(hidden[1..].iter().all(|h| !h), "every wall and plate shows: {hidden:?}");
        flat.remove(4); // the wall brick in front of the middle one (x 0, z -20)
        let hidden = hidden_with(&lib, &flat, 64, 160, &|_, _| {}).unwrap();
        assert!(!hidden[0], "with a wall gone the middle brick shows");
    }
}
