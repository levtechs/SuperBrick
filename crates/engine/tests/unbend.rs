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
    let engine::joints::Motion::Revolute { axis } = j.motion else { panic!("{:?}", j.motion) };
    e.execute(Cmd::Rotate { ids: vec![2], axis, angle: degrees, pivot: j.point, free: true }).unwrap();
    e
}

/// Whether the hinge top sits square to the base.
fn straight(e: &Engine) -> bool {
    engine::flatten::square(&(e.model.parts[&1].rot.transpose() * e.model.parts[&2].rot))
}

fn same(a: DMat3, b: DMat3) -> bool {
    a.abs_diff_eq(b, 1e-6)
}

#[test]
fn unbending_straightens_the_hinge_and_rebending_brings_added_pieces_along() {
    let mut e = swung(40.0);
    assert!(!straight(&e));
    let (bent_rot, bent_pos) = (e.model.parts[&2].rot, e.model.parts[&2].pos);

    e.execute(Cmd::Unbend { file: 0 }).unwrap();
    assert!(same(e.model.parts[&1].rot, DMat3::IDENTITY), "the base stays put");
    assert!(same(e.model.parts[&2].rot, DMat3::IDENTITY), "{:?}", e.model.parts[&2].rot);
    assert!(e.model.parts[&2].pos.length() < 1e-6);
    assert!(straight(&e));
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
    let mut e = swung(-30.0);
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
    let mut e = swung(30.0);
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
    // Bending back always puts the real pose back.
    e.execute(Cmd::Rebend { file: sub }).unwrap();
    assert!(e.unbent_line(sub).is_none());
}

#[test]
fn a_hinge_goes_to_the_nearest_quarter_turn_not_back_to_straight() {
    let mut e = swung(70.0);
    let (axis, point) = match hinge(&e) {
        engine::joints::Joint { motion: engine::joints::Motion::Revolute { axis }, point, .. } => (axis, point),
        j => panic!("{:?}", j.motion),
    };
    let bent = e.model.parts[&2].pos;
    e.execute(Cmd::Unbend { file: 0 }).unwrap();
    assert!(straight(&e));
    let quarter = DMat3::from_axis_angle(axis, 90f64.to_radians());
    assert!(same(e.model.parts[&2].rot, quarter), "{:?}", e.model.parts[&2].rot);
    let expected = point + DMat3::from_axis_angle(axis, 20f64.to_radians()) * (bent - point);
    assert!(e.model.parts[&2].pos.distance(expected) < 1e-6);
}

#[test]
fn a_plate_turned_on_one_stud_squares_up_about_that_stud() {
    // A 1x2 plate on one stud of a 2x2 brick, half of it hanging off, turned 30 degrees.
    let mut e = engine("1 4 0 0 0 1 0 0 0 1 0 0 0 1 3003.dat\n1 1 20 -8 10 1 0 0 0 1 0 0 0 1 3023.dat\n");
    let straight_pos = e.model.parts[&2].pos;
    let stud = DVec3::new(10.0, 0.0, 10.0);
    e.execute(Cmd::Rotate { ids: vec![2], axis: DVec3::NEG_Y, angle: 30.0, pivot: stud, free: true }).unwrap();
    assert!(e.model.parts[&2].pos.distance(straight_pos) > 1.0);
    e.execute(Cmd::Unbend { file: 0 }).unwrap();
    assert!(same(e.model.parts[&2].rot, DMat3::IDENTITY), "{:?}", e.model.parts[&2].rot);
    assert!(e.model.parts[&2].pos.distance(straight_pos) < 1e-6, "{:?}", e.model.parts[&2].pos);
    assert!(same(e.model.parts[&1].rot, DMat3::IDENTITY), "the bigger piece stays");
    e.execute(Cmd::Rebend { file: 0 }).unwrap();
    assert!(!same(e.model.parts[&2].rot, DMat3::IDENTITY));
}

/// Seat `part` on `target` by connector labels, at the ends furthest along `-along`, trying the
/// connect poses until `part` is joined to every piece in `want`.
fn seat(e: &mut Engine, part: u64, label: &str, target: u64, target_label: &str, along: DVec3, want: &[u64]) {
    let ends: connectors::Analysis =
        serde_json::from_value(connectors::request(&e.model, 0, serde_json::json!({"action":"endpoints"})).unwrap()).unwrap();
    let end = |p: u64, l: &str| {
        ends.connectors
            .iter()
            .filter(|c| c.part == p && c.label == l)
            .min_by(|a, b| a.position.dot(along).total_cmp(&b.position.dot(along)))
            .unwrap_or_else(|| panic!("#{p} has no {l}"))
            .endpoint()
    };
    let (source, to) = (end(part, label), end(target, target_label));
    let ids: Vec<u64> = e.model.parts.keys().copied().collect();
    for pose in 0..8 {
        let mut trial = Engine::from_model(e.lib.clone(), e.model.clone());
        if trial.execute(Cmd::Connect { ids: ids.clone(), file: 0, source: source.clone(), target: to.clone(), pose }).is_err() {
            continue;
        }
        let joints = connectors::analyze(&trial.model, 0).unwrap().graph.joints;
        if want.iter().all(|w| joints.iter().any(|j| (j.a, j.b) == (part.min(*w), part.max(*w)))) {
            e.execute(Cmd::Connect { ids, file: 0, source, target: to, pose }).unwrap();
            return;
        }
    }
    panic!("could not seat #{part} on {want:?}");
}

#[test]
fn a_piece_clipped_on_while_straight_bends_back_even_with_two_hinges_on_one_axis() {
    // Two hinge bricks side by side on one axis, bases on one plate, tops under another: the
    // turned side reaches round to the fixed one through the second hinge.
    let axis = {
        let one = swung(0.0);
        let engine::joints::Motion::Revolute { axis } = hinge(&one).motion else { panic!() };
        if axis.x.abs() > 0.9 { DVec3::X } else { DVec3::Z }
    };
    let o = axis * 40.0;
    let mut e = engine(&format!(
        "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3937.dat\n1 1 0 0 0 1 0 0 0 1 0 0 0 1 3938.dat\n\
         1 4 {} 0 {} 1 0 0 0 1 0 0 0 1 3937.dat\n1 1 {} 0 {} 1 0 0 0 1 0 0 0 1 3938.dat\n",
        o.x, o.z, o.x, o.z
    ));
    let plate = |e: &mut Engine, at: DVec3| {
        e.execute(Cmd::Add {
            file: 0,
            parts: vec![PartSpec { name: "3710.dat".into(), color: 2, pos: at, rot: DMat3::IDENTITY, id: None }],
            free: true,
        })
        .unwrap()["ids"][0]
            .as_u64()
            .unwrap()
    };
    let under = plate(&mut e, DVec3::new(0.0, 300.0, 0.0));
    seat(&mut e, under, "stud", 1, "anti-stud", axis, &[1, 3]);
    let j = hinge(&e);
    e.execute(Cmd::Rotate { ids: vec![2, 4], axis, angle: 40.0, pivot: j.point, free: true }).unwrap();
    let over = plate(&mut e, DVec3::new(0.0, -300.0, 0.0));
    seat(&mut e, over, "anti-stud", 2, "stud", axis, &[2, 4]);
    let bent: Vec<(DMat3, DVec3)> = [2, 4, over].iter().map(|id| (e.model.parts[id].rot, e.model.parts[id].pos)).collect();

    e.execute(Cmd::Unbend { file: 0 }).unwrap();
    assert!(straight(&e));
    let added = plate(&mut e, DVec3::new(0.0, -400.0, 0.0));
    seat(&mut e, added, "anti-stud", over, "stud", axis, &[over]);
    let rel = |e: &Engine| {
        let (p, t) = (&e.model.parts[&added], &e.model.parts[&2]);
        (t.rot.transpose() * p.rot, t.rot.transpose() * (p.pos - t.pos))
    };
    let held = rel(&e);

    e.execute(Cmd::Rebend { file: 0 }).unwrap();
    for (k, id) in [2, 4, over].iter().enumerate() {
        assert!(same(e.model.parts[id].rot, bent[k].0) && e.model.parts[id].pos.distance(bent[k].1) < 1e-6, "#{id} back where it was");
    }
    let now = rel(&e);
    assert!(same(now.0, held.0) && now.1.distance(held.1) < 1e-6, "the added plate came along: {now:?} vs {held:?}");
}
