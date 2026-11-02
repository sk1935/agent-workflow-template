//! The engine process (`agent_workflow studio --handshake`) and plain HTTP over loopback.
//!
//! The shell owns the process through its stdin: closing stdin asks the engine to stop.
//! Engine stderr (and anything after the handshake on stdout) goes to the engine log.

use std::fs::OpenOptions;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};

use serde::Deserialize;

use crate::settings::{log, Paths, Settings};

const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(20);
const STOP_GRACE: Duration = Duration::from_secs(3);

pub struct Proc {
    child: Child,
    stdin: Option<ChildStdin>,
    pub port: u16,
    pub token: String,
    pub started: Instant,
}

#[derive(Deserialize)]
struct Handshake {
    port: u16,
    token: String,
}

impl Proc {
    /// Starts the engine, preferring `port` (to keep the page's origin) and falling back to a
    /// free port when that one is taken.
    pub fn start(paths: &Paths, settings: &Settings, port: Option<u16>) -> Result<Proc, String> {
        if let Some(p) = port.filter(|p| *p != 0) {
            match Self::spawn(paths, settings, p) {
                Ok(proc) => return Ok(proc),
                Err(e) => log(format!("engine on port {p} failed ({e}); trying a free port")),
            }
        }
        Self::spawn(paths, settings, 0)
    }

    fn spawn(paths: &Paths, settings: &Settings, port: u16) -> Result<Proc, String> {
        let mut err = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&paths.engine_log)
            .map_err(|e| format!("engine log: {e}"))?;
        let _ = writeln!(err, "--- engine start, port {port}, {} project(s)", settings.projects.len());
        let mut cmd = Command::new(&paths.python);
        cmd.args(["-I", "-B", "-m", "agent_workflow", "studio", "--handshake", "--me", settings.me.as_str()])
            .arg("--port")
            .arg(port.to_string());
        for root in &settings.projects {
            cmd.arg("--root").arg(root);
        }
        let mut child = cmd
            .current_dir(&paths.data)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(err)
            .spawn()
            .map_err(|e| format!("spawn {}: {e}", paths.python.display()))?;
        let stdout = child.stdout.take().expect("piped stdout");
        let (tx, rx) = mpsc::channel();
        let drain_log = paths.engine_log.clone();
        std::thread::spawn(move || {
            let mut reader = BufReader::new(stdout);
            let mut line = String::new();
            let _ = tx.send(reader.read_line(&mut line).map(|_| line));
            // Keep draining so a chatty engine never blocks on a full pipe.
            if let Ok(mut out) = OpenOptions::new().create(true).append(true).open(drain_log) {
                let _ = std::io::copy(&mut reader, &mut out);
            }
        });
        let line = match rx.recv_timeout(HANDSHAKE_TIMEOUT) {
            Ok(Ok(line)) if !line.is_empty() => line,
            other => {
                let _ = child.kill();
                let status = child.wait().map(|s| s.to_string()).unwrap_or_default();
                return Err(match other {
                    Err(_) => "no handshake in time".into(),
                    _ => format!("engine exited before the handshake ({status})"),
                });
            }
        };
        let hs: Handshake = match serde_json::from_str(line.trim()) {
            Ok(hs) => hs,
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(format!("bad handshake {line:?}: {e}"));
            }
        };
        log(format!("engine pid {} on port {}", child.id(), hs.port));
        Ok(Proc { stdin: child.stdin.take(), child, port: hs.port, token: hs.token, started: Instant::now() })
    }

    /// `Some(status)` once the process has exited.
    pub fn exited(&mut self) -> Option<String> {
        match self.child.try_wait() {
            Ok(Some(status)) => Some(status.to_string()),
            Ok(None) => None,
            Err(e) => Some(e.to_string()),
        }
    }

    /// Closes stdin and waits; kills the process if it has not exited after the grace period.
    pub fn stop(mut self) {
        drop(self.stdin.take());
        let deadline = Instant::now() + STOP_GRACE;
        while Instant::now() < deadline {
            if let Ok(Some(status)) = self.child.try_wait() {
                log(format!("engine stopped ({status})"));
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        log("engine did not stop in time; killing it");
        let _ = self.child.kill();
        let _ = self.child.wait();
    }

    pub fn kill(&mut self) {
        let _ = self.child.kill();
    }
}

fn connect(port: u16, read_timeout: Duration) -> std::io::Result<TcpStream> {
    let stream = TcpStream::connect_timeout(&SocketAddr::from(([127, 0, 0, 1], port)), Duration::from_secs(2))?;
    stream.set_read_timeout(Some(read_timeout))?;
    stream.set_write_timeout(Some(Duration::from_secs(5)))?;
    Ok(stream)
}

fn request(stream: &mut TcpStream, port: u16, token: &str, path: &str) -> std::io::Result<()> {
    write!(
        stream,
        "GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nX-Engine-Token: {token}\r\nAccept: */*\r\n\r\n"
    )
}

/// One authenticated GET; returns the parsed JSON body of a 200 response.
pub fn get<T: for<'de> Deserialize<'de>>(port: u16, token: &str, path: &str) -> Result<T, String> {
    let mut stream = connect(port, Duration::from_secs(15)).map_err(|e| e.to_string())?;
    request(&mut stream, port, token, path).map_err(|e| e.to_string())?;
    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).map_err(|e| e.to_string())?;
    let text = String::from_utf8_lossy(&raw);
    let (head, body) = text.split_once("\r\n\r\n").ok_or("malformed response")?;
    let status = head.split_whitespace().nth(1).unwrap_or("");
    if status != "200" {
        return Err(format!("{path}: HTTP {status}"));
    }
    serde_json::from_str(body).map_err(|e| format!("{path}: {e}"))
}

/// Follows `/api/events` and calls `on_event` for `hello` and every `change`. Returns when the
/// stream ends, the engine stops answering (pings come every 15 s), or `keep_going` says stop.
pub fn follow_events(
    port: u16,
    token: &str,
    keep_going: impl Fn() -> bool,
    mut on_event: impl FnMut(),
) -> Result<(), String> {
    let mut stream = connect(port, Duration::from_secs(40)).map_err(|e| e.to_string())?;
    request(&mut stream, port, token, "/api/events").map_err(|e| e.to_string())?;
    let mut reader = BufReader::new(stream);
    let mut line = String::new();
    reader.read_line(&mut line).map_err(|e| e.to_string())?;
    if line.split_whitespace().nth(1) != Some("200") {
        return Err(format!("events: {}", line.trim()));
    }
    // Skip the response headers.
    loop {
        line.clear();
        if reader.read_line(&mut line).map_err(|e| e.to_string())? == 0 {
            return Ok(());
        }
        if line.trim().is_empty() {
            break;
        }
    }
    let mut pending = false;
    loop {
        line.clear();
        if reader.read_line(&mut line).map_err(|e| e.to_string())? == 0 || !keep_going() {
            return Ok(());
        }
        let l = line.trim_end();
        if l.starts_with("event:") {
            pending = true;
        } else if l.is_empty() && pending {
            pending = false;
            on_event();
        }
    }
}
