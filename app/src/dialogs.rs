//! Native file dialogs that cannot take the app down, and a log for panics.
//!
//! rfd reads the chosen path from an open panel with `URL().unwrap()`. When macOS hands
//! back no URL, that unwrap panics inside a window callback and winit quits the app on
//! the spot, without a crash report. Open panels here read the `URLs` list instead
//! (`pick_files` / `pick_folders`), and every call, saving too, is caught, so a dialog that fails
//! becomes a message instead of a crash.
use std::io::Write;
use std::path::PathBuf;

fn guarded<T>(f: impl FnOnce() -> Option<T>) -> Result<Option<T>, String> {
    std::panic::catch_unwind(std::panic::AssertUnwindSafe(f)).map_err(|payload| {
        let text = payload
            .downcast_ref::<&str>()
            .map(|s| s.to_string())
            .or_else(|| payload.downcast_ref::<String>().cloned())
            .unwrap_or_else(|| "unknown error".into());
        format!("The macOS file dialog failed ({text}).")
    })
}

/// One folder, or None when cancelled.
pub fn pick_folder(dialog: rfd::FileDialog) -> Result<Option<PathBuf>, String> {
    guarded(|| dialog.pick_folders().and_then(|v| v.into_iter().next()))
}

/// One file, or None when cancelled.
pub fn pick_file(dialog: rfd::FileDialog) -> Result<Option<PathBuf>, String> {
    guarded(|| dialog.pick_files().and_then(|v| v.into_iter().next()))
}

/// A file name to save under, or None when cancelled. Save panels have no URL list to
/// read instead, so this one relies on the catch alone.
pub fn save_file(dialog: rfd::FileDialog) -> Result<Option<PathBuf>, String> {
    guarded(|| dialog.save_file())
}

/// Where panics are written: `~/Library/Logs/SuperBrick/crash.log`.
pub fn crash_log() -> Option<PathBuf> {
    std::env::var_os("HOME")
        .map(|home| PathBuf::from(home).join("Library/Logs/SuperBrick/crash.log"))
}

/// Started from Finder, the app's stderr goes nowhere, and a panic in the window makes
/// winit quit without a crash report. Keep each panic's message and backtrace in a log
/// (caught ones too, such as a failing dialog), then run the usual hook.
pub fn log_panics() {
    let default = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        if let Some(path) = crash_log() {
            if let Some(dir) = path.parent() {
                let _ = std::fs::create_dir_all(dir);
            }
            if let Ok(mut file) = std::fs::OpenOptions::new()
                .create(true)
                .append(true)
                .open(&path)
            {
                let when = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_secs())
                    .unwrap_or(0);
                let _ = writeln!(
                    file,
                    "--- unix time {when} · sb {} · pid {} · thread {}\n{info}\n{}\n",
                    env!("CARGO_PKG_VERSION"),
                    std::process::id(),
                    std::thread::current().name().unwrap_or("unnamed"),
                    std::backtrace::Backtrace::force_capture()
                );
            }
        }
        default(info);
    }));
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_panicking_dialog_becomes_a_message() {
        let r: Result<Option<u8>, String> = super::guarded(|| panic!("no URL"));
        assert!(r.unwrap_err().contains("no URL"));
        assert_eq!(super::guarded(|| Some(3)).unwrap(), Some(3));
    }
}
