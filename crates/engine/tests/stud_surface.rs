use engine::{Cmd, Engine, PartSpec};
use glam::{DMat3, DVec3};
use ldraw::{Document, Library};
use std::sync::{Arc, OnceLock};

fn lib() -> Arc<Library> {
    static LIB: OnceLock<Arc<Library>> = OnceLock::new();
    LIB.get_or_init(|| Arc::new(Library::open_default().expect("LDraw library required for integration tests")))
        .clone()
}

/// A 1x2 plate on a 2x2 plate, both tipped by `tilt` about the origin.
fn tipped(tilt: DMat3) -> Engine {
    let mut e = Engine::new(lib(), Document::parse(b"0 main\r\n", "model.ldr"), None);
    let spec = |name: &str, pos: DVec3| PartSpec { name: name.into(), color: 4, pos: tilt * pos, rot: tilt, id: None };
    e.execute(Cmd::Add {
        file: 0,
        parts: vec![spec("3022.dat", DVec3::ZERO), spec("3023.dat", DVec3::new(0.0, -8.0, -10.0))],
        free: true,
    })
    .unwrap();
    e
}

#[test]
fn a_piece_on_tipped_studs_turns_about_those_studs() {
    let tilt = DMat3::from_rotation_z(22.5f64.to_radians());
    let mut e = tipped(tilt);
    let s = e.stud_surface(&[2]).expect("the 1x2 sits on the 2x2's studs");
    assert!(s.axis.distance(tilt * DVec3::NEG_Y) < 1e-6, "{:?}", s.axis);
    // The pivot is on the plate's stud grid, on its top face.
    let local = tilt.transpose() * s.pivot;
    assert!(local.y.abs() < 0.5, "{local:?}");
    for v in [local.x, local.z] {
        assert!((v / 10.0 - (v / 10.0).round()).abs() < 1e-6, "{local:?}");
    }
    // A quarter turn about it lands the plate on the same studs, still tipped.
    e.execute(Cmd::Rotate { ids: vec![2], axis: s.axis, angle: 90.0, pivot: s.pivot, free: false }).unwrap();
    let p = &e.model.parts[&2];
    assert!((p.rot * DVec3::NEG_Y).distance(s.axis) < 1e-6, "still studs-out along the surface");
    assert!((tilt.transpose() * (p.rot * DVec3::X)).x.abs() < 1e-6, "turned a quarter in the surface");
    let after = e.stud_surface(&[2]).expect("still held by the same studs");
    assert!(after.axis.distance(s.axis) < 1e-6);
}

#[test]
fn a_loose_piece_has_no_stud_surface() {
    let mut e = Engine::new(
        lib(),
        Document::parse(b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3003.dat\r\n1 4 200 0 0 1 0 0 0 1 0 0 0 1 3003.dat\r\n", "model.ldr"),
        None,
    );
    assert!(e.stud_surface(&[1]).is_none());
}
