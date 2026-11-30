//! Replaying an agent's draft stack: fitted rotations settle where they were proposed without
//! searching again, and a clash between drafts blames the newer one.
use engine::{Cmd, Engine, PartSpec};
use glam::{DMat3, DVec3};
use std::sync::Arc;

fn scene() -> Engine {
    Engine::new(
        Arc::new(ldraw::Library::open_default().unwrap()),
        ldraw::Document::parse(
            b"0 Draft replay\n1 4 0 0 0 1 0 0 0 1 0 0 0 1 3004.dat\n1 1 0 0 20 1 0 0 0 1 0 0 0 1 3005.dat\n",
            "replay.ldr",
        ),
        None,
    )
}

fn rotate_draft(e: &mut Engine) -> u64 {
    e.observe("claude");
    let pivot = e.model.parts[&1].pos;
    let v = e
        .propose("claude".into(), 1, Cmd::Rotate { ids: vec![1], axis: DVec3::NEG_Y, angle: 90., pivot, free: false })
        .unwrap();
    v["draft"].as_u64().unwrap()
}

#[test]
fn a_fitted_rotation_replays_from_its_recorded_offset() {
    let mut e = scene();
    let id = rotate_draft(&mut e);
    let draft = e.drafts.ops.iter().find(|d| d.id == id).unwrap().clone();
    assert_eq!(draft.fits.len(), 1, "the rotation's reseat is recorded");
    let delta = DVec3::from_array(draft.fits[0].expect("a searched fit"));
    assert!(delta.length() > 0.0, "this rotation needs reseating");
    let placed = e.effective_model("claude").parts[&1].clone();
    assert!((placed.pos - delta).length() < 1e-9, "{:?} vs {delta:?}", placed.pos);

    // Replay uses the record: a recorded offset that differs from what a search would find is
    // still what the replay applies.
    let other = [delta.x + 2.0, delta.y, delta.z];
    e.drafts.ops.iter_mut().find(|d| d.id == id).unwrap().fits = vec![Some(other)];
    e.forget_effective_model();
    let replayed = e.effective_model("claude").parts[&1].pos;
    assert!((replayed - DVec3::from_array(other)).length() < 1e-9, "{replayed:?}");

    // A draft saved before offsets were recorded still replays (with a short search).
    e.drafts.ops.iter_mut().find(|d| d.id == id).unwrap().fits.clear();
    e.forget_effective_model();
    let legacy = e.effective_model("claude").parts[&1].clone();
    assert_eq!(legacy.pos, placed.pos);
    assert_eq!(legacy.rot, placed.rot);
}

#[test]
fn a_clash_between_drafts_blocks_the_newer_draft() {
    let mut e = scene();
    e.observe("claude");
    // The earlier draft adds a brick beside the model; the clash check names this brick as the
    // moving side, which used to make the earlier draft take the blame.
    let first = e
        .propose(
            "claude".into(),
            1,
            Cmd::Add {
                file: 0,
                parts: vec![PartSpec {
                    name: "3005.dat".into(),
                    color: 2,
                    pos: DVec3::new(60., 0., 20.),
                    rot: DMat3::IDENTITY,
                    id: None,
                }],
                free: false,
            },
        )
        .unwrap()["draft"]
        .as_u64()
        .unwrap();
    // A later draft proposed without seeing the first (another process), so nothing refused it:
    // it moves #2 onto the new brick.
    let mut later = e.drafts.ops.iter().find(|d| d.id == first).unwrap().clone();
    later.id = first + 1;
    later.commands = vec![Cmd::Move { ids: vec![2], delta: DVec3::new(60., 0., 0.), free: false }];
    later.allocated.clear();
    later.fits.clear();
    later.dependencies.clear();
    later.refs.clear();
    later.base = [(2, e.model.parts[&2].content_hash())].into_iter().collect();
    later.touched = Default::default();
    later.touched.modified.insert(2);
    e.load_drafts(vec![later]);
    let state = |e: &Engine, id: u64| e.drafts.ops.iter().find(|d| d.id == id).unwrap().state.clone();
    assert_eq!(state(&e, first), "pending", "the earlier, checked draft stays");
    assert_eq!(state(&e, first + 1), "blocked", "the clashing newer draft is blocked");
}

/// An in-memory stand-in for the project's stored memo, shared by the engines that open it.
#[derive(Clone, Default)]
struct Memo(Arc<std::sync::Mutex<Vec<(u64, Vec<u64>)>>>);
impl engine::ValidationMemo for Memo {
    fn entries(&mut self) -> Vec<(u64, Vec<u64>)> {
        self.0.lock().unwrap().clone()
    }
    fn remember(&mut self, state: u64, ids: &[u64]) {
        self.0.lock().unwrap().push((state, ids.to_vec()));
    }
}

#[test]
fn a_remembered_check_never_hides_a_new_clash() {
    let mut e = scene();
    e.observe("claude");
    let add = Cmd::Add {
        file: 0,
        parts: vec![PartSpec { name: "3005.dat".into(), color: 2, pos: DVec3::new(60., 0., 20.), rot: DMat3::IDENTITY, id: None }],
        free: false,
    };
    let first = e.propose("claude".into(), 1, add).unwrap()["draft"].as_u64().unwrap();
    let drafts = e.drafts.ops.clone();
    let memo = Memo::default();
    let open = |drafts: Vec<engine::drafts::Draft>| {
        let mut n = Engine::from_model(e.lib.clone(), e.model.clone());
        n.drafts.ops = drafts;
        n.set_validation_memo(Box::new(memo.clone()));
        n.refresh_drafts();
        n
    };
    let state = |e: &Engine, id: u64| e.drafts.ops.iter().find(|d| d.id == id).unwrap().state.clone();

    // First open checks and remembers; the second finds the same state and stays as it was.
    assert_eq!(state(&open(drafts.clone()), first), "pending");
    assert_eq!(memo.0.lock().unwrap().len(), 1);
    assert_eq!(state(&open(drafts.clone()), first), "pending");

    // A newer draft, from a process that never saw the first, moves #2 onto its brick. Only the
    // newer draft's parts are checked again, and that is enough to find the clash.
    let mut later = drafts.iter().find(|d| d.id == first).unwrap().clone();
    later.id = first + 1;
    later.commands = vec![Cmd::Move { ids: vec![2], delta: DVec3::new(60., 0., 0.), free: false }];
    later.allocated.clear();
    later.fits.clear();
    later.dependencies.clear();
    later.refs.clear();
    later.base = [(2, e.model.parts[&2].content_hash())].into_iter().collect();
    later.touched = Default::default();
    later.touched.modified.insert(2);
    let mut both = drafts.clone();
    both.push(later);
    let n = open(both);
    assert_eq!(state(&n, first), "pending");
    assert_eq!(state(&n, first + 1), "blocked", "{:?}", n.drafts.ops);
}

#[test]
fn a_window_defers_the_draft_check_and_takes_only_current_verdicts() {
    let mut e = scene();
    e.observe("claude");
    let add = Cmd::Add {
        file: 0,
        parts: vec![PartSpec { name: "3005.dat".into(), color: 2, pos: DVec3::new(60., 0., 20.), rot: DMat3::IDENTITY, id: None }],
        free: false,
    };
    let first = e.propose("claude".into(), 1, add).unwrap()["draft"].as_u64().unwrap();
    let mut later = e.drafts.ops.iter().find(|d| d.id == first).unwrap().clone();
    later.id = first + 1;
    later.commands = vec![Cmd::Move { ids: vec![2], delta: DVec3::new(60., 0., 0.), free: false }];
    later.allocated.clear();
    later.fits.clear();
    later.dependencies.clear();
    later.refs.clear();
    later.base = [(2, e.model.parts[&2].content_hash())].into_iter().collect();
    later.touched = Default::default();
    later.touched.modified.insert(2);

    // The window's engine: taking in the clashing draft costs nothing and decides nothing yet.
    e.defer_draft_checks = true;
    let generation = e.draft_check_generation;
    e.load_drafts(vec![later]);
    let state = |e: &Engine, id: u64| e.drafts.ops.iter().find(|d| d.id == id).unwrap().state.clone();
    assert_eq!(state(&e, first + 1), "pending");
    assert!(e.draft_check_generation > generation);

    // The background checker, on a copy.
    let check = |e: &Engine| {
        let mut c = Engine::from_model(e.lib.clone(), e.model.clone());
        c.drafts.ops = e.drafts.ops.clone();
        engine::connectors::in_background(|| c.refresh_drafts());
        c.drafts.ops.iter().map(|o| (o.id, o.state.clone(), o.reason.clone())).collect::<Vec<_>>()
    };
    let verdicts = check(&e);
    // Verdicts on a state that has changed since are dropped (the checker runs again).
    let started = e.draft_check_generation;
    e.execute(Cmd::Paint { ids: vec![1], color: 14 }).unwrap();
    assert!(!e.apply_draft_check(started, verdicts));
    assert_eq!(state(&e, first + 1), "pending");
    // Current ones land.
    let started = e.draft_check_generation;
    assert!(e.apply_draft_check(started, check(&e)));
    assert_eq!(state(&e, first), "pending");
    assert_eq!(state(&e, first + 1), "blocked");
}
