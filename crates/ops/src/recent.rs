//! The start page's lists, kept in the app's `prefs.json`: Recent (projects the app made, or the
//! user listed, opened at that path) and Unlisted (everything else: projects made by scripts or
//! agents, copies, moved files). Shared with the command line so agent-made projects show up.
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use store::Store;

/// Where the app keeps recovery copies; `prefs.json` sits next to that folder.
pub fn recovery_dir() -> PathBuf {
    ldraw::app_env("RECOVERY_DIR").map(PathBuf::from).unwrap_or_else(|| {
        let support = PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join("Library/Application Support");
        let old = support.join("cad/recovery");
        let new = support.join("SuperBrick/recovery");
        if !new.exists() && old.exists() { old } else { new }
    })
}
pub fn prefs_path() -> PathBuf {
    recovery_dir().parent().map(Path::to_path_buf).unwrap_or_default().join("prefs.json")
}
pub fn load() -> Value {
    std::fs::read(prefs_path()).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_else(|| json!({}))
}
pub fn save(v: &Value) {
    let p = prefs_path();
    if let Some(dir) = p.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let tmp = p.with_extension(format!("json.{}.tmp", std::process::id()));
    if std::fs::write(&tmp, serde_json::to_vec_pretty(v).unwrap_or_default()).is_ok() {
        let _ = std::fs::rename(tmp, p);
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum List {
    Recent,
    Unlisted,
}
impl List {
    fn key(self) -> &'static str {
        match self {
            List::Recent => "recent_files",
            List::Unlisted => "unlisted_files",
        }
    }
    fn cap(self) -> usize {
        match self {
            List::Recent => 24,
            List::Unlisted => 60,
        }
    }
}

/// A model file opened recently (newest first in the list).
#[derive(Clone, Debug)]
pub struct Recent {
    pub path: PathBuf,
    pub opened: u64,
}

fn read(all: &Value, list: List) -> Vec<Recent> {
    all[list.key()]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|r| Some(Recent { path: PathBuf::from(r["path"].as_str()?), opened: r["opened"].as_u64().unwrap_or(0) }))
        .collect()
}
fn write(all: &mut Value, list: List, files: &[Recent]) {
    all[list.key()] = Value::Array(files.iter().map(|r| json!({"path": r.path, "opened": r.opened})).collect());
}
fn canonical(path: &Path) -> PathBuf {
    std::fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf())
}
fn now() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

pub fn files(list: List) -> Vec<Recent> {
    read(&load(), list)
}

/// Put `path` at the top of `list` (and off the other one). Recovery copies are not remembered,
/// and files that are gone drop out.
pub fn touch(path: &Path, list: List) {
    let path = canonical(path);
    if std::fs::canonicalize(recovery_dir()).is_ok_and(|d| path.starts_with(d)) {
        return;
    }
    let mut all = load();
    for l in [List::Recent, List::Unlisted] {
        let mut files = read(&all, l);
        files.retain(|r| r.path != path && r.path.exists());
        if l == list {
            files.insert(0, Recent { path: path.clone(), opened: now() });
            files.truncate(l.cap());
        }
        write(&mut all, l, &files);
    }
    save(&all);
}

/// Take `path` off both lists.
pub fn forget(path: &Path) {
    let path = canonical(path);
    let mut all = load();
    for l in [List::Recent, List::Unlisted] {
        let mut files = read(&all, l);
        files.retain(|r| r.path != path);
        write(&mut all, l, &files);
    }
    save(&all);
}

/// Whether the start page lists this file under Recent: plain LDraw files always, a project only
/// where the app made it or the user listed it.
pub fn is_listed(path: &Path) -> bool {
    !is_project(path) || Store::open(path).is_ok_and(|s| s.listed_here(path))
}
fn is_project(path: &Path) -> bool {
    path.extension().is_some_and(|e| e.eq_ignore_ascii_case("sb"))
}

/// List the project here (or unlist it) and move it to that list, keeping when it was opened.
pub fn set_listed(path: &Path, listed: bool) -> Result<(), String> {
    if is_project(path) {
        Store::open(path)?.set_listed(listed.then_some(path))?;
    }
    let path = canonical(path);
    let mut all = load();
    let (from, to) = if listed { (List::Unlisted, List::Recent) } else { (List::Recent, List::Unlisted) };
    let (mut a, mut b) = (read(&all, from), read(&all, to));
    let opened = a.iter().chain(b.iter()).find(|r| r.path == path).map_or_else(now, |r| r.opened);
    a.retain(|r| r.path != path);
    b.retain(|r| r.path != path);
    let at = b.iter().position(|r| r.opened < opened).unwrap_or(b.len());
    b.insert(at, Recent { path, opened });
    write(&mut all, from, &a);
    write(&mut all, to, &b);
    save(&all);
    Ok(())
}

/// Note a project made from the command line or by an agent, so the Unlisted tab can show it.
pub fn made_outside_the_app(path: &Path) {
    if !cfg!(test) {
        touch(path, List::Unlisted);
    }
}

/// Before projects carried where they were listed, every project on the Recent list counted as
/// listed. Mark those once so they stay put.
pub fn migrate() {
    let mut all = load();
    if all["listing"].as_u64() == Some(1) {
        return;
    }
    for r in read(&all, List::Recent) {
        if is_project(&r.path) && r.path.exists() {
            if let Ok(mut s) = Store::open(&r.path) {
                if s.meta("listed_at").ok().flatten().is_none() {
                    let _ = s.set_listed(Some(&r.path));
                }
            }
        }
    }
    all = load();
    all["listing"] = json!(1);
    save(&all);
}
