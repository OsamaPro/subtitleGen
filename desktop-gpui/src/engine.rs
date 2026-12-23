//! Manages the local Python FastAPI engine lifecycle (127.0.0.1:8765).
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command};
use std::time::Duration;

pub const PORT: u16 = 8765;

pub struct EngineGuard(Option<Child>);

impl Drop for EngineGuard {
    fn drop(&mut self) {
        if let Some(mut c) = self.0.take() {
            let _ = c.kill();
        }
    }
}

pub fn is_running() -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], PORT).into();
    TcpStream::connect_timeout(&addr, Duration::from_millis(250)).is_ok()
}

fn configure(cmd: &mut Command) {
    cmd.args(["--port", &PORT.to_string(), "--parent-pid", &std::process::id().to_string()]);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
}

pub fn ensure_started() -> EngineGuard {
    if is_running() {
        return EngineGuard(None);
    }
    // 1. Release sidecar next to executable
    if let Ok(cur) = std::env::current_exe() {
        if let Some(dir) = cur.parent() {
            let bin = if cfg!(windows) { "subtitlegen-engine.exe" } else { "subtitlegen-engine" };
            let exe = dir.join("engine-dist").join(bin);
            if exe.exists() {
                let mut cmd = Command::new(&exe);
                if let Some(p) = exe.parent() {
                    cmd.current_dir(p);
                }
                configure(&mut cmd);
                if let Ok(child) = cmd.spawn() {
                    return EngineGuard(Some(child));
                }
            }
        }
    }
    // 2. Dev backend/.venv/Scripts/python.exe run.py
    let backend = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("backend");
    let venv_py = if cfg!(windows) {
        backend.join(".venv").join("Scripts").join("python.exe")
    } else {
        backend.join(".venv").join("bin").join("python")
    };
    let py = if venv_py.exists() { venv_py.into_os_string() } else { "python".into() };
    let mut cmd = Command::new(py);
    cmd.arg("run.py").current_dir(&backend);
    configure(&mut cmd);
    EngineGuard(cmd.spawn().ok())
}
