use engine::{flatten::square, Cmd, Engine, PartSpec};
use glam::{DMat3, DVec3};
use ldraw::{Document, Library};
use std::sync::{Arc, OnceLock};

fn lib() -> Arc<Library> {
    static LIB: OnceLock<Arc<Library>> = OnceLock::new();
    LIB.get_or_init(|| Arc::new(Library::open_default().expect("LDraw library required for integration tests")))
        .clone()
}

fn brick(pos: DVec3, rot: DMat3) -> PartSpec {
    PartSpec { name: "3003.dat".into(), color: 4, pos, rot, id: None }
}

/// World placement of every piece, flattened through the subbuild.
fn world(e: &Engine) -> Vec<(DVec3, DMat3)> {
    e.model.flat(0).into_iter().map(|p| (p.pos, p.rot)).collect()
}

#[test]
fn an_angled_subbuild_turns_flat_and_the_model_does_not_move() {
    let mut e = Engine::new(lib(), Document::parse(b"0 main\r\n", "model.ldr"), None);
    // A cap tilted 22.5 degrees on a hinge: three bricks share the tilt, one sits square.
    let tilt = DMat3::from_rotation_z(22.5f64.to_radians());
    let at = |x: f64, y: f64| DVec3::new(100.0, -50.0, 30.0) + tilt * DVec3::new(x, y, 0.0);
    e.execute(Cmd::Add {
        file: 0,
        parts: vec![
            brick(at(0.0, 0.0), tilt),
            brick(at(40.0, 0.0), tilt),
            brick(at(20.0, -24.0), tilt),
            brick(DVec3::new(-200.0, 0.0, 0.0), DMat3::IDENTITY),
        ],
        free: true,
    })
    .unwrap();
    let ids: Vec<_> = e.model.parts.keys().copied().collect();
    let sub = e.execute(Cmd::MakeSubbuild { ids, name: "cap".into() }).unwrap()["file"].as_u64().unwrap() as usize;
    let before = world(&e);
    let bytes = e.model.doc.to_bytes();

    let (rot, offset) = e.model.flat_frame(sub).expect("most pieces sit at an angle");
    e.execute(Cmd::ReframeSubbuild { file: sub, rot, offset }).unwrap();

    // Inside the subbuild the tilted bricks now sit square, studs up, on the brick grid.
    let inside: Vec<_> = e.model.parts.values().filter(|p| p.file == sub).collect();
    let flat: Vec<_> = inside.iter().filter(|p| square(&p.rot)).collect();
    assert_eq!(flat.len(), 3, "the three tilted bricks are square now");
    for p in &flat {
        assert!((p.rot * DVec3::NEG_Y).distance(DVec3::NEG_Y) < 1e-9, "studs up");
        let on = |v: f64, step: f64| (v / step - (v / step).round()).abs() < 1e-6;
        assert!(on(p.pos.x, 10.0) && on(p.pos.y, 8.0) && on(p.pos.z, 10.0), "on the grid: {:?}", p.pos);
    }
    // In the model nothing moved.
    let after = world(&e);
    assert_eq!(before.len(), after.len());
    for ((p, r), (q, s)) in before.iter().zip(&after) {
        assert!(p.distance(*q) < 1e-6, "{p:?} moved to {q:?}");
        assert!(r.abs_diff_eq(*s, 1e-6));
    }
    // Once flat, it stays as it is; and undo puts the old angle back.
    assert!(e.model.flat_frame(sub).is_none());
    e.undo(false).unwrap();
    assert_eq!(e.model.doc.to_bytes(), bytes);
}

#[test]
fn a_square_subbuild_or_the_main_model_is_left_alone() {
    let mut e = Engine::new(
        lib(),
        Document::parse(b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3003.dat\r\n1 1 60 0 0 1 0 0 0 1 0 0 0 1 3003.dat\r\n", "model.ldr"),
        None,
    );
    assert!(e.model.flat_frame(0).is_none());
    let sub = e.execute(Cmd::MakeSubbuild { ids: vec![1, 2], name: "pair".into() }).unwrap()["file"].as_u64().unwrap() as usize;
    assert!(e.model.flat_frame(sub).is_none());
    assert!(e
        .execute(Cmd::ReframeSubbuild { file: 0, rot: DMat3::IDENTITY, offset: DVec3::ZERO })
        .is_err());
    assert!(e
        .execute(Cmd::ReframeSubbuild { file: sub, rot: DMat3::from_diagonal(DVec3::new(-1.0, 1.0, 1.0)), offset: DVec3::ZERO })
        .is_err(), "a mirror is not a turn");
}

#[test]
fn a_sideways_built_subbuild_stays_standing_the_way_it_stands_in_the_model() {
    let mut e = Engine::new(lib(), Document::parse(b"0 main\r\n", "model.ldr"), None);
    // Studs facing sideways (+z), as on a SNOT face, and the whole thing leaning 20 degrees.
    let lean = DMat3::from_rotation_z(20f64.to_radians()) * DMat3::from_rotation_x(-90f64.to_radians());
    let at = |x: f64| DVec3::new(x * 1.1, 0.0, 0.0);
    e.execute(Cmd::Add {
        file: 0,
        parts: vec![brick(at(0.0), lean), brick(at(60.0), lean), brick(at(120.0), lean)],
        free: true,
    })
    .unwrap();
    let ids: Vec<_> = e.model.parts.keys().copied().collect();
    let sub = e.execute(Cmd::MakeSubbuild { ids, name: "face".into() }).unwrap()["file"].as_u64().unwrap() as usize;
    let (rot, offset) = e.model.flat_frame(sub).unwrap();
    e.execute(Cmd::ReframeSubbuild { file: sub, rot, offset }).unwrap();
    for p in e.model.parts.values().filter(|p| p.file == sub) {
        assert!(square(&p.rot));
        let studs = p.rot * DVec3::NEG_Y;
        assert!(studs.distance(DVec3::Z) < 1e-9, "studs still face sideways, not turned up: {studs:?}");
    }
}
