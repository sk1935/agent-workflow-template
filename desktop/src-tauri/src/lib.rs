//! Agent Studio shell — M0 probe.
//!
//! Proves the risky parts before the real build: the bundled Python engine starts from the app
//! bundle, an unsigned app can post notifications, a click opens the right task, closing the
//! window keeps the app alive, and Cmd-Q asks first while work is running.

use std::collections::HashSet;
use std::fs::OpenOptions;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use serde::Deserialize;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent};

#[cfg(target_os = "macos")]
mod notify;
#[cfg(target_os = "macos")]
mod quit;

const MAIN: &str = "main";
const POLL: Duration = Duration::from_secs(3);

#[derive(Deserialize)]
struct Handshake {
    port: u16,
    token: String,
}

#[derive(Deserialize)]
struct Attention {
    items: Vec<Item>,
    running: usize,
}

#[derive(Deserialize)]
struct Item {
    task_id: String,
    status: String,
    objective: String,
}

struct Engine {
    child: Mutex<Option<Child>>,
    // Closing stdin tells the engine to shut down cleanly.
    stdin: Mutex<Option<ChildStdin>>,
    port: u16,
    token: String,
    running: Mutex<usize>,
    quitting: AtomicBool,
}

fn data_dir(app: &AppHandle) -> PathBuf {
    let dir = app.path().app_data_dir().expect("app data dir");
    std::fs::create_dir_all(&dir).expect("create app data dir");
    dir
}

fn logger(dir: &Path) -> impl Fn(String) + Send + Sync + 'static {
    let path = dir.join("probe.log");
    move |line: String| {
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(&path) {
            let _ = writeln!(f, "{line}");
        }
        eprintln!("{line}");
    }
}

fn start_engine(app: &AppHandle) -> Result<Engine, String> {
    let res = app.path().resource_dir().map_err(|e| e.to_string())?;
    let python = res.join("python/bin/python3.12");
    let script = res.join("engine/m0_engine.py");
    let root = data_dir(app).join("projects/demo");
    let mut child = Command::new(&python)
        .arg("-I")
        .arg(&script)
        .arg(&root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| format!("spawn {}: {e}", python.display()))?;
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap())
        .read_line(&mut line)
        .map_err(|e| e.to_string())?;
    let hs: Handshake = serde_json::from_str(&line).map_err(|e| format!("handshake {line:?}: {e}"))?;
    let stdin = child.stdin.take();
    Ok(Engine {
        child: Mutex::new(Some(child)),
        stdin: Mutex::new(stdin),
        port: hs.port,
        token: hs.token,
        running: Mutex::new(0),
        quitting: AtomicBool::new(false),
    })
}

fn stop_engine(engine: &Engine) {
    drop(engine.stdin.lock().unwrap().take());
    if let Some(mut child) = engine.child.lock().unwrap().take() {
        for _ in 0..20 {
            if matches!(child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// Minimal HTTP GET over loopback; the probe avoids pulling in an HTTP client crate.
fn attention(engine: &Engine) -> Result<Attention, String> {
    let mut s = TcpStream::connect(("127.0.0.1", engine.port)).map_err(|e| e.to_string())?;
    s.set_read_timeout(Some(Duration::from_secs(5))).ok();
    write!(
        s,
        "GET /api/attention HTTP/1.0\r\nHost: 127.0.0.1:{}\r\nX-Engine-Token: {}\r\n\r\n",
        engine.port, engine.token
    )
    .map_err(|e| e.to_string())?;
    let mut body = String::new();
    s.read_to_string(&mut body).map_err(|e| e.to_string())?;
    let json = body.split_once("\r\n\r\n").map(|(_, b)| b).unwrap_or_default();
    serde_json::from_str(json).map_err(|e| format!("{e}: {body}"))
}

fn show_main(app: &AppHandle, task: Option<&str>) {
    let engine = app.state::<Engine>();
    let url = match task {
        Some(t) => format!("http://127.0.0.1:{}/#{}", engine.port, t),
        None => format!("http://127.0.0.1:{}/", engine.port),
    };
    logger(&data_dir(app))(format!("show_main task={task:?}"));
    if let Some(w) = app.get_webview_window(MAIN) {
        if task.is_some() {
            let _ = w.navigate(url.parse().unwrap());
        }
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    } else {
        let _ = WebviewWindowBuilder::new(app, MAIN, WebviewUrl::External(url.parse().unwrap()))
            .title("Agent Studio")
            .inner_size(1280.0, 820.0)
            .min_inner_size(900.0, 600.0)
            .build();
    }
}

fn watch(app: AppHandle, log: impl Fn(String) + Send + Sync + 'static) {
    std::thread::spawn(move || {
        let state_file = data_dir(&app).join("notified.json");
        let mut seen: HashSet<String> = std::fs::read_to_string(&state_file)
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_default();
        loop {
            let engine = app.state::<Engine>();
            if engine.quitting.load(Ordering::SeqCst) {
                return;
            }
            match attention(&engine) {
                Ok(a) => {
                    *engine.running.lock().unwrap() = a.running;
                    let current: HashSet<String> =
                        a.items.iter().map(|i| format!("{}:{}", i.task_id, i.status)).collect();
                    for item in &a.items {
                        let key = format!("{}:{}", item.task_id, item.status);
                        if seen.contains(&key) {
                            continue;
                        }
                        let what = match item.status.as_str() {
                            "approved" => "等你授权发送",
                            "waiting_input" => "等你补充信息",
                            "paused" => "已暂停，等你决定",
                            _ => "需要你",
                        };
                        log(format!("notify {key}"));
                        #[cfg(target_os = "macos")]
                        notify::post(&key, what, &item.objective, &item.task_id);
                    }
                    // Forget items that left the inbox so a later return notifies again.
                    if current != seen {
                        seen = current;
                        let _ = std::fs::write(&state_file, serde_json::to_string(&seen).unwrap());
                    }
                }
                Err(e) => log(format!("attention error: {e}")),
            }
            std::thread::sleep(POLL);
        }
    });
}

pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let handle = app.handle().clone();
            let log = logger(&data_dir(&handle));
            let engine = start_engine(&handle).map_err(|e| {
                log(format!("engine failed: {e}"));
                e
            })?;
            log(format!("engine on port {}", engine.port));
            app.manage(engine);
            #[cfg(target_os = "macos")]
            {
                let h = handle.clone();
                notify::init(
                    move |task| {
                        let h2 = h.clone();
                        let _ = h.run_on_main_thread(move || show_main(&h2, Some(&task)));
                    },
                    logger(&data_dir(&handle)),
                );
            }
            #[cfg(target_os = "macos")]
            {
                let (h1, h2) = (handle.clone(), handle.clone());
                let installed = quit::install(
                    move || *h1.state::<Engine>().running.lock().unwrap(),
                    move || {
                        let engine = h2.state::<Engine>();
                        engine.quitting.store(true, Ordering::SeqCst);
                        stop_engine(&engine);
                    },
                    logger(&data_dir(&handle)),
                );
                log(format!("Cmd-Q hook installed={installed}"));
            }
            show_main(&handle, None);
            watch(handle.clone(), log);
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the window only hides it; work and notifications carry on.
            if let WindowEvent::CloseRequested { api, .. } = event {
                if !window.app_handle().state::<Engine>().quitting.load(Ordering::SeqCst) {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("build app")
        .run(|app, event| match event {
            // Only a destroyed last window gets here without a code; keep running in the Dock.
            RunEvent::ExitRequested { api, code: None, .. } => api.prevent_exit(),
            RunEvent::Reopen { .. } => show_main(app, None),
            RunEvent::Exit => {
                logger(&data_dir(app))("RunEvent::Exit".into());
                stop_engine(&app.state::<Engine>());
            }
            _ => {}
        });
}
