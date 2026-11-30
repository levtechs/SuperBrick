use engine::{Cmd, Engine};
use glam::{DMat3, DVec3};
use std::sync::Arc;

fn engine(text: &str) -> Engine {
    let doc = ldraw::Document::parse(text.as_bytes(), "model.ldr");
    Engine::new(Arc::new(ldraw::Library::open_default().unwrap()), doc, None)
}

/// What the model shows: every piece's name, colour and world placement, in a stable order.
fn shown(e: &Engine) -> Vec<(String, i32, [i64; 12])> {
    let mut out: Vec<_> = e
        .model
        .flat(0)
        .into_iter()
        .map(|p| {
            let mut key = [0i64; 12];
            for (k, v) in p.pos.to_array().into_iter().chain(p.rot.to_cols_array()).enumerate() {
                key[k] = (v * 1000.0).round() as i64;
            }
            (p.name.to_lowercase(), p.color.0, key)
        })
        .collect();
    out.sort();
    out
}

fn instances(e: &Engine, name: &str) -> Vec<u64> {
    e.model.parts.values().filter(|p| p.name.eq_ignore_ascii_case(name)).map(|p| p.id).collect()
}

/// Two bricks (one in the main colour) made into a subbuild, then the copy turned and moved.
fn built() -> (Engine, usize, u64) {
    let mut e = engine("1 16 0 0 0 1 0 0 0 1 0 0 0 1 3003.dat\n1 1 60 0 0 1 0 0 0 1 0 0 0 1 3001.dat\n");
    let sub = e.execute(Cmd::MakeSubbuild { ids: vec![1, 2], name: "pair".into() }).unwrap()["file"].as_u64().unwrap() as usize;
    let inst = instances(&e, "pair.ldr")[0];
    e.execute(Cmd::Paint { ids: vec![inst], color: 4 }).unwrap();
    e.execute(Cmd::Rotate { ids: vec![inst], axis: DVec3::Y, angle: 90.0, pivot: DVec3::ZERO, free: true }).unwrap();
    e.execute(Cmd::Move { ids: vec![inst], delta: DVec3::new(100.0, -24.0, 60.0), free: true }).unwrap();
    (e, sub, inst)
}

#[test]
fn the_last_copy_comes_apart_in_place_and_keeps_its_ids() {
    let (mut e, sub, inst) = built();
    let before = shown(&e);
    let bytes = e.model.doc.to_bytes();

    let placed = e.execute(Cmd::DissolveSubbuild { id: inst }).unwrap();
    let mut ids: Vec<u64> = placed["ids"].as_array().unwrap().iter().map(|v| v.as_u64().unwrap()).collect();
    ids.sort();
    assert_eq!(ids, vec![1, 2], "the pieces keep their ids");
    assert!(instances(&e, "pair.ldr").is_empty());
    assert!(e.model.parts.values().all(|p| p.file != sub), "the subbuild is empty");
    assert!(e.model.parts.values().all(|p| p.file == 0));
    assert_eq!(shown(&e), before, "the model looks the same");
    assert_eq!(e.model.parts[&1].color, 4, "a main-colour piece takes the copy's colour");
    assert_eq!(e.model.parts[&2].color, 1);
    assert_eq!(e.model.selection.iter().copied().collect::<Vec<_>>(), vec![1, 2]);

    e.undo(false).unwrap();
    assert_eq!(e.model.doc.to_bytes(), bytes);
    assert_eq!(instances(&e, "pair.ldr"), vec![inst]);
}

#[test]
fn other_copies_stay_and_the_pieces_are_new() {
    let (mut e, _, inst) = built();
    e.execute(Cmd::Copy { ids: vec![inst], delta: DVec3::new(0.0, 0.0, 200.0), count: 1 }).unwrap();
    let before = shown(&e);
    let copies = instances(&e, "pair.ldr");
    assert_eq!(copies.len(), 2);

    let placed = e.execute(Cmd::DissolveSubbuild { id: inst }).unwrap();
    let ids: Vec<u64> = placed["ids"].as_array().unwrap().iter().map(|v| v.as_u64().unwrap()).collect();
    assert_eq!(ids.len(), 2);
    assert!(ids.iter().all(|id| *id != 1 && *id != 2), "new pieces: {ids:?}");
    assert_eq!(instances(&e, "pair.ldr"), copies.into_iter().filter(|c| *c != inst).collect::<Vec<_>>());
    assert!(e.model.parts.contains_key(&1) && e.model.parts.contains_key(&2), "the subbuild keeps its pieces");
    assert_eq!(shown(&e), before);
}

#[test]
fn a_plain_piece_is_not_a_subbuild() {
    let (mut e, _, _) = built();
    let piece = e.model.parts.values().find(|p| p.file != 0).unwrap().id;
    assert!(e.execute(Cmd::DissolveSubbuild { id: piece }).is_err());
    assert!(e.model.parts[&piece].rot.abs_diff_eq(e.model.parts[&piece].rot, 0.0));
    let _ = DMat3::IDENTITY;
}

#[test]
fn a_dissolved_name_can_be_used_again() {
    let (mut e, sub, inst) = built();
    e.execute(Cmd::DissolveSubbuild { id: inst }).unwrap();
    assert_eq!(e.model.leftover_subbuild("pair.ldr"), Some(sub));
    assert!(!e.model.subbuild_name_taken("pair.ldr"));
    let files = e.model.doc.files.len();
    let again = e.execute(Cmd::MakeSubbuild { ids: vec![1, 2], name: "pair".into() }).unwrap()["file"].as_u64().unwrap() as usize;
    assert_eq!(again, sub, "the leftover file is filled again");
    assert_eq!(e.model.doc.files.len(), files, "no second file of the same name");
    assert_eq!(instances(&e, "pair.ldr").len(), 1);
    assert!(e.model.subbuild_name_taken("pair.ldr"));

    // Renaming another subbuild onto a leftover's name moves the leftover aside.
    let (mut e, _, inst) = built();
    e.execute(Cmd::DissolveSubbuild { id: inst }).unwrap();
    let other = e.execute(Cmd::MakeSubbuild { ids: vec![1], name: "one".into() }).unwrap()["file"].as_u64().unwrap() as usize;
    e.execute(Cmd::RenameSubbuild { file: other, name: "pair".into() }).unwrap();
    assert_eq!(e.model.doc.file_index("pair.ldr"), Some(other));
    assert!(e.model.doc.file_index("pair (taken apart).ldr").is_some());
}
