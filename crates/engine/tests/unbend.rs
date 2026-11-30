use engine::{connectors, Cmd, Engine, PartSpec};
use glam::{DMat3, DVec3};
use std::sync::Arc;

fn engine(text: &str) -> Engine {
    let doc = ldraw::Document::parse(text.as_bytes(), "hinge.ldr");
    Engine::new(Arc::new(ldraw::Library::open_default().unwrap()), doc, None)
}

fn hinge(e: &Engine) -> engine::joints::Joint {
    connectors::analyze(&e.model, 0)
        .unwrap()
        .graph
        .joints
        .into_iter()
        .find(|j| j.label.contains("hinge"))
        .expect("the hinge joint")
}

/// A 1x2 hinge brick (3937 base, 3938 top) with its top swung `degrees` about the hinge.
fn swung(degrees: f64) -> Engine {
    let mut e = engine("1 4 0 0 0 1 0 0 0 1 0 0 0 1 3937.dat\n1 1 0 0 0 1 0 0 0 1 0 0 0 1 3938.dat\n");
    let j = hinge(&e);
    assert!(j.rest.is_none(), "assembled straight: {:?}", j.rest);
    let engine::joints::Motion::Revolute { axis } = j.motion else { panic!("{:?}", j.motion) };
    e.execute(Cmd::Rotate { ids: vec![2], axis, angle: degrees, pivot: j.point, free: true }).unwrap();
    e
}

fn same(a: DMat3, b: DMat3) -> bool {
    a.abs_diff_eq(b, 1e-6)
}

#[test]
fn unbending_straightens_the_hinge_and_rebending_brings_added_pieces_along() {
    let mut e = swung(45.0);
    let rest = hinge(&e).rest.expect("swung off straight");
    assert!((rest.angle.abs() - 45.0).abs() < 0.5, "{rest:?}");
    let (bent_rot, bent_pos) = (e.model.parts[&2].rot, e.model.parts[&2].pos);

    e.execute(Cmd::Unbend { file: 0 }).unwrap();
    assert!(same(e.model.parts[&1].rot, DMat3::IDENTITY), "the base stays put");
    assert!(same(e.model.parts[&2].rot, DMat3::IDENTITY), "{:?}", e.model.parts[&2].rot);
    assert!(e.model.parts[&2].pos.length() < 1e-6);
    assert!(hinge(&e).rest.is_none(), "straight now");
    assert!(e.execute(Cmd::Unbend { file: 0 }).is_err(), "only once");

    // A plate put on the straightened top's studs while it is straight.
    let added = e
        .execute(Cmd::Add {
            file: 0,
            parts: vec![PartSpec { name: "3023.dat".into(), color: 14, pos: DVec3::new(0.0, -200.0, 0.0), rot: DMat3::IDENTITY, id: None }],
            free: true,
        })
        .unwrap()["ids"][0]
        .as_u64()
        .unwrap();
    let ends: connectors::Analysis =
        serde_json::from_value(connectors::request(&e.model, 0, serde_json::json!({"action":"endpoints"})).unwrap()).unwrap();
    let stud = ends.connectors.iter().filter(|c| c.part == 2 && c.label == "stud").min_by(|a, b| a.position.y.total_cmp(&b.position.y)).expect("the top's studs");
    let anti = ends.connectors.iter().find(|c| c.part == added && c.label == "anti-stud").unwrap();
    e.execute(Cmd::Connect { ids: vec![1, 2, added], file: 0, source: anti.endpoint(), target: stud.endpoint(), pose: 0 }).unwrap();
    let placed = (e.model.parts[&added].rot, e.model.parts[&added].pos);
    assert!(
        connectors::analyze(&e.model, 0).unwrap().graph.joints.iter().any(|j| (j.a, j.b) == (2, added)),
        "the plate sits on the hinge top's studs"
    );

    e.execute(Cmd::Rebend { file: 0 }).unwrap();
    let top = &e.model.parts[&2];
    assert!(same(top.rot, bent_rot), "{:?}", top.rot);
    assert!(top.pos.distance(bent_pos) < 1e-6);
    let plate = &e.model.parts[&added];
    assert!(same(plate.rot, bent_rot * placed.0), "the plate folded back with the top");
    let j = hinge(&e);
    let expected = j.point + bent_rot * (placed.1 - j.point);
    assert!(plate.pos.distance(expected) < 1e-6, "{:?} vs {expected:?}", plate.pos);
    assert!(e.unbent_line(0).is_none());
    assert!(e.execute(Cmd::Rebend { file: 0 }).is_err(), "nothing left to bend back");
}

#[test]
fn undo_takes_an_unbend_back_whole() {
    let mut e = swung(-60.0);
    let bytes = e.model.doc.to_bytes();
    e.execute(Cmd::Unbend { file: 0 }).unwrap();
    assert!(e.unbent_line(0).is_some());
    let written = String::from_utf8(e.bent_bytes().unwrap()).unwrap();
    assert!(!written.contains("UNBENT"), "the written model is bent as it really is");
    assert_eq!(written.as_bytes(), bytes.as_slice());
    assert!(e.unbent_line(0).is_some(), "writing leaves the preview on");
    e.undo(false).unwrap();
    assert_eq!(e.model.doc.to_bytes(), bytes);
    assert!(e.unbent_line(0).is_none());
}

#[test]
fn nothing_to_unbend_without_hinges() {
    let mut e = engine("1 4 0 0 0 1 0 0 0 1 0 0 0 1 3003.dat\n1 4 0 -24 0 1 0 0 0 1 0 0 0 1 3003.dat\n");
    assert!(e.execute(Cmd::Unbend { file: 0 }).is_err());
}

#[test]
fn an_unbent_subbuild_only_clashes_with_its_own_pieces() {
    let mut e = swung(90.0);
    let sub = e.execute(Cmd::MakeSubbuild { ids: vec![1, 2], name: "cap".into() }).unwrap()["file"].as_u64().unwrap() as usize;
    // Something in the main model right where the straightened top will be.
    let instance = e.model.parts.values().find(|p| p.file == 0).unwrap();
    let (at, turn) = (instance.pos, instance.rot);
    e.execute(Cmd::Add {
        file: 0,
        parts: vec![PartSpec { name: "3938.dat".into(), color: 2, pos: at, rot: turn, id: None }],
        free: true,
    })
    .unwrap();
    e.execute(Cmd::Unbend { file: sub }).expect("the main model's pieces do not count while previewing");
    let top = e.model.parts.values().find(|p| p.file == sub && p.name == "3938.dat").unwrap();
    assert!(same(top.rot, DMat3::IDENTITY));
    // Bending back is checked against everything again: the blocker shares the hinge with the
    // bent top too, so that is refused and the preview stays until the blocker moves.
    let err = e.execute(Cmd::Rebend { file: sub }).unwrap_err();
    assert!(err.contains("collides"), "{err}");
    assert!(e.unbent_line(sub).is_some());
    let blocker = e.model.parts.values().filter(|p| p.file == 0 && p.name == "3938.dat").map(|p| p.id).max().unwrap();
    e.execute(Cmd::Remove { ids: vec![blocker] }).unwrap();
    e.execute(Cmd::Rebend { file: sub }).unwrap();
    assert!(e.unbent_line(sub).is_none());
}
