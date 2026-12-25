//! Transitional full-connector backend. Native transactions remain the only writer.
use crate::{Model, Result, joints::JointGraph};
use glam::{DMat3, DVec3};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{Child, ChildStdin, ChildStdout, Stdio},
    sync::{Mutex, OnceLock},
};
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Endpoint {
    pub part: u64,
    pub leaf: Option<usize>,
    pub index: Option<usize>,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Connector {
    pub part: u64,
    pub leaf: usize,
    pub index: usize,
    pub position: DVec3,
    pub axis: DVec3,
    pub label: String,
}
impl Connector {
    pub fn endpoint(&self) -> Endpoint {
        Endpoint {
            part: self.part,
            leaf: Some(self.leaf),
            index: Some(self.index),
        }
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Analysis {
    pub graph: JointGraph,
    pub connectors: Vec<Connector>,
    #[serde(default)]
    pub near_joints: Vec<NearJoint>,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct NearJoint {
    pub source: Endpoint,
    pub target: Endpoint,
    pub distance: f64,
    pub position: DVec3,
    pub label: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Pose {
    pub id: u64,
    pub pos: DVec3,
    pub rot: DMat3,
}
struct Backend {
    child: Child,
    input: ChildStdin,
    output: BufReader<ChildStdout>,
}
impl Drop for Backend {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
fn start() -> Result<Backend> {
    let installed = ldraw::installed_share("connectors");
    let data = ldraw::app_env("CONNECTOR_DATA")
        .map(PathBuf::from)
        .or_else(|| installed.filter(|p| p.join("bench/snaps.py").is_file()));
    let (bench, shadow) = if let Some(data) = data {
        (data.join("bench"), data.join("shadow"))
    } else {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
        (
            root.join("bench-next"),
            root.join("data-next/ldcad_shadow/LDCadShadowLibrary-main"),
        )
    };
    let mut child = ldraw::runtime::python_command()?
        .arg("-u")
        .arg("-c")
        .arg(include_str!("connectors.py"))
        .arg(bench)
        .arg(shadow)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| format!("Connector backend {}: {e}", ldraw::runtime::NEEDS_PYTHON))?;
    Ok(Backend {
        input: child.stdin.take().unwrap(),
        output: BufReader::new(child.stdout.take().unwrap()),
        child,
    })
}
thread_local! {
    static BACKGROUND: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}
/// Run `f` with this thread's backend requests going to a process of their own, so a long
/// background check never makes an interactive request wait for the shared checker.
pub fn in_background<T>(f: impl FnOnce() -> T) -> T {
    let was = BACKGROUND.with(|b| b.replace(true));
    let out = f();
    BACKGROUND.with(|b| b.set(was));
    out
}

/// The last full checks, newest last: the whole request (every part, pose and id) and its reply.
static RECENT: Mutex<Vec<(String, Value)>> = Mutex::new(Vec::new());
const RECENT_MAX: usize = 32;
fn recent(request: &str) -> Option<Value> {
    let mut all = RECENT.lock().unwrap_or_else(|e| e.into_inner());
    let k = all.iter().position(|(r, _)| r == request)?;
    let hit = all.remove(k);
    let value = hit.1.clone();
    all.push(hit);
    Some(value)
}
fn remember(request: String, value: Value) {
    let mut all = RECENT.lock().unwrap_or_else(|e| e.into_inner());
    if all.len() >= RECENT_MAX {
        all.remove(0);
    }
    all.push((request, value));
}

pub fn request(model: &Model, file: usize, mut action: Value) -> Result<Value> {
    if file >= model.doc.files.len() {
        return Err("unknown model file".into());
    }
    let ids: std::collections::HashMap<_, _> = model
        .parts
        .values()
        .filter(|p| p.file == file)
        .map(|p| (p.line, p.id))
        .collect();
    let hidden: std::collections::HashSet<_> = model
        .parts
        .values()
        .filter(|p| p.hidden)
        .map(|p| (0, p.file, p.line))
        .collect();
    let parts: Vec<_> = model
        .flat(file)
        .iter()
        .map(|p| {let hidden=p.ancestors.iter().chain(std::iter::once(&p.src)).any(|s|hidden.contains(s));json!({"id":ids.get(&p.root_line),"name":p.name,"color":p.color.0,"step":p.step,"pos":p.pos,"rot":p.rot,"hidden":hidden})})
        .collect();
    action["parts"] = json!(parts);
    action["roots"] = json!(
        model
            .parts
            .values()
            .filter(|p| p.file == file)
            .map(|p| json!({"id":p.id,"pos":p.pos,"rot":p.rot}))
            .collect::<Vec<_>>()
    );
    // Exact request equality includes every source pose: never reuse validation after an edit.
    static DRAG_CACHE: OnceLock<Mutex<Option<(Value, Value)>>> = OnceLock::new();
    let cacheable = action["action"] == "drag";
    if cacheable {
        if let Some((key, value)) = DRAG_CACHE
            .get_or_init(|| Mutex::new(None))
            .lock()
            .map_err(|_| "drag cache poisoned")?
            .as_ref()
        {
            if key == &action {
                return Ok(value.clone());
            }
        }
    }
    let validate = action["action"] == "validate";
    static SERVICE: OnceLock<Mutex<Option<Backend>>> = OnceLock::new();
    // Interactive endpoint discovery must never queue behind a planner/drag solve.
    static PICK_SERVICE: OnceLock<Mutex<Option<Backend>>> = OnceLock::new();
    // The checker keeps its own process (and pair cache): a cold full check never blocks a drag.
    static CHECK_SERVICE: OnceLock<Mutex<Option<Backend>>> = OnceLock::new();
    static BACKGROUND_SERVICE: OnceLock<Mutex<Option<Backend>>> = OnceLock::new();
    let service = if BACKGROUND.with(|b| b.get()) {
        &BACKGROUND_SERVICE
    } else {
        match action["action"].as_str() {
        Some("endpoints" | "compatible") => &PICK_SERVICE,
        Some("validate" | "check_candidates") => &CHECK_SERVICE,
        _ => &SERVICE,
        }
    };
    // Every session checks the state it shares with the others, so most full checks repeat one
    // that was just made: those are answered here, without waiting for the checker's process.
    let text = action.to_string();
    let repeats = validate && !BACKGROUND.with(|b| b.get());
    if let Some(value) = repeats.then(|| recent(&text)).flatten() {
        return Ok(value);
    }
    let mut slot = service
        .get_or_init(|| Mutex::new(None))
        .lock()
        .map_err(|_| "connector service lock poisoned")?;
    // The same check may have been made while this one waited.
    if let Some(value) = repeats.then(|| recent(&text)).flatten() {
        return Ok(value);
    }
    if slot.is_none() {
        let backend = start()?;
        if std::ptr::eq(service, &BACKGROUND_SERVICE) {
            // Background checks may run slower; they must never take CPU from the window.
            lower_priority(backend.child.id());
        }
        *slot = Some(backend);
    }
    let service = slot.as_mut().unwrap();
    let result = (|| -> Result<Value> {
        writeln!(service.input, "{text}").map_err(|e| e.to_string())?;
        let mut line = String::new();
        service
            .output
            .read_line(&mut line)
            .map_err(|e| e.to_string())?;
        if line.is_empty() {
            return Err("Connector backend stopped. Check Python/NumPy (SB_PYTHON) and shadow library installation".into());
        }
        let value: Value = serde_json::from_str(&line).map_err(|e| e.to_string())?;
        if let Some(e) = value.get("error").and_then(Value::as_str) {
            return Err(e.into());
        }
        Ok(value["result"].clone())
    })();
    if service.child.try_wait().ok().flatten().is_some() {
        *slot = None;
    }
    if let (true, Ok(value)) = (repeats, &result) {
        remember(text, value.clone());
    }
    if cacheable {
        if let Ok(value) = &result {
            *DRAG_CACHE
                .get_or_init(|| Mutex::new(None))
                .lock()
                .map_err(|_| "drag cache poisoned")? = Some((action, value.clone()));
        }
    }
    result
}
/// Run a process at a lower CPU priority (`nice` 10), so it yields to the window.
pub fn lower_priority(pid: u32) {
    #[cfg(unix)]
    unsafe {
        libc::setpriority(libc::PRIO_PROCESS, pid as libc::id_t, 10);
    }
}
pub fn analyze(model: &Model, file: usize) -> Result<Analysis> {
    serde_json::from_value(request(model, file, json!({"action":"analyze"}))?)
        .map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_repeated_check_is_answered_from_the_last_few() {
        assert!(recent("0").is_none());
        for k in 0..RECENT_MAX {
            remember(k.to_string(), json!(k));
        }
        assert_eq!(recent("0"), Some(json!(0)));
        remember("new".into(), json!("new"));
        assert_eq!(RECENT.lock().unwrap().len(), RECENT_MAX);
        assert_eq!(recent("0"), Some(json!(0)), "used lately, so kept");
        assert!(recent("1").is_none(), "the one unused for longest went");
    }
}
