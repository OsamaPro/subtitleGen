//! Tauri shell: owns the window and the lifecycle of the Python engine process.
//! - release: spawns `engine-dist/subtitlegen-engine[.exe]` from Tauri's bundled resource_dir.
//! - debug:   spawns `backend/.venv` python with `run.py` (or system python).
//! The engine also receives `--parent-pid` and exits automatically if this process dies.

use std::net::{SocketAddr, TcpStream};
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{AppHandle, Manager, RunEvent};

const PORT: u16 = 8765;

struct Engine(Mutex<Option<Child>>);

fn engine_running() -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], PORT).into();
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

fn configure_cmd(cmd: &mut Command) {
    cmd.args(["--port", &PORT.to_string(), "--parent-pid", &std::process::id().to_string()]);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
}

#[cfg(debug_assertions)]
fn spawn_engine(_app: &AppHandle) -> Option<Child> {
    use std::path::PathBuf;
    let backend = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("backend");
    let venv_py = if cfg!(windows) {
        backend.join(".venv").join("Scripts").join("python.exe")
    } else {
        backend.join(".venv").join("bin").join("python")
    };
    let py = if venv_py.exists() { venv_py.into_os_string() } else { "python".into() };
    let mut cmd = Command::new(py);
    cmd.arg("run.py").current_dir(&backend);
    configure_cmd(&mut cmd);
    cmd.spawn().map_err(|e| eprintln!("failed to start dev engine: {e}")).ok()
}

#[cfg(not(debug_assertions))]
fn strip_verbatim(p: std::path::PathBuf) -> std::path::PathBuf {
    #[cfg(windows)]
    {
        let s = p.to_string_lossy();
        if let Some(stripped) = s.strip_prefix(r"\\?\") {
            return std::path::PathBuf::from(stripped);
        }
    }
    p
}

#[cfg(not(debug_assertions))]
fn log_launcher(msg: &str) {
    use std::io::Write;
    let base = std::env::var_os("APPDATA")
        .or_else(|| std::env::var_os("HOME"))
        .map(std::path::PathBuf::from);
    if let Some(dir) = base {
        let log_dir = dir.join("SubtitleGen");
        let _ = std::fs::create_dir_all(&log_dir);
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(log_dir.join("launcher.log"))
        {
            let _ = writeln!(f, "{msg}");
        }
    }
}

#[cfg(not(debug_assertions))]
fn spawn_engine(app: &AppHandle) -> Option<Child> {
    let bin = if cfg!(windows) { "subtitlegen-engine.exe" } else { "subtitlegen-engine" };
    let mut candidates: Vec<std::path::PathBuf> = Vec::new();
    if let Ok(res) = app.path().resource_dir() {
        let res = strip_verbatim(res);
        candidates.push(res.join("engine-dist").join(bin));
        candidates.push(res.join("resources").join("engine-dist").join(bin));
    }
    if let Ok(cur) = std::env::current_exe() {
        if let Some(dir) = strip_verbatim(cur).parent() {
            candidates.push(dir.join("engine-dist").join(bin));
            candidates.push(dir.join("resources").join("engine-dist").join(bin));
        }
    }

    let Some(exe) = candidates.iter().find(|p| p.exists()).cloned() else {
        let msg = format!("engine binary not found; checked: {candidates:?}");
        eprintln!("{msg}");
        log_launcher(&msg);
        return None;
    };

    let mut cmd = Command::new(&exe);
    if let Some(parent) = exe.parent() {
        cmd.current_dir(parent);
    }
    configure_cmd(&mut cmd);
    match cmd.spawn() {
        Ok(child) => {
            log_launcher(&format!("spawned engine pid={} path={}", child.id(), exe.display()));
            Some(child)
        }
        Err(e) => {
            let msg = format!("engine spawn failed ({}): {e}", exe.display());
            eprintln!("{msg}");
            log_launcher(&msg);
            None
        }
    }
}

fn stop_engine(app: &AppHandle) {
    if let Some(state) = app.try_state::<Engine>() {
        if let Some(mut child) = state.0.lock().unwrap().take() {
            let _ = child.kill();
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Engine(Mutex::new(None)))
        .setup(|app| {
            if !engine_running() {
                let proc = spawn_engine(app.handle());
                *app.state::<Engine>().0.lock().unwrap() = proc;
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building SubtitleGen")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                stop_engine(app);
            }
        });
}
