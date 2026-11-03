//! Agent Studio shell.
//!
//! Starts the bundled engine (`agent_workflow studio --handshake`), shows its page, restarts it
//! if it crashes, posts a notification for each new attention item, and keeps the Dock badge at
//! the attention count. Closing the window keeps everything running; Cmd-Q stops the engine,
//! asking first while work is running. The page gets three commands (pick a folder, add or
//! remove a project), granted only to the current engine address in the main window.

mod engine;
#[cfg(target_os = "macos")]
mod notify;
#[cfg(target_os = "macos")]
mod quit;
mod settings;
mod text;

use std::collections::{BTreeSet, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use serde::Deserialize;
use tauri::ipc::CapabilityBuilder;
use tauri::menu::{AboutMetadata, Menu, MenuItem, PredefinedMenuItem, Submenu, WINDOW_SUBMENU_ID};
use tauri::webview::{NewWindowResponse, PageLoadEvent};
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent, Wry};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

use engine::Proc;
use settings::{log, Paths, Settings};

const MAIN: &str = "main";
const NAME: &str = "Agent Studio";
const PAGE_COMMANDS: [&str; 3] = ["allow-pick-folder", "allow-add-project", "allow-remove-project"];

#[derive(Default)]
struct Live {
    port: u16,
    token: String,
    generation: u64,
    // False while the engine is restarting or down; the window may not load the port then.
    alive: bool,
}

struct Shell {
    paths: Paths,
    settings: Mutex<Option<Settings>>,
    proc: Mutex<Option<Proc>>,
    live: Mutex<Live>,
    // Serializes engine restarts (crash recovery, adding or removing a project).
    restart: Mutex<()>,
    granted: Mutex<HashSet<u16>>,
    // A notification target that arrived before the page could take it.
    pending: Mutex<Option<(String, String)>>,
    page_ready: AtomicBool,
    running: AtomicUsize,
    focused: AtomicBool,
    quitting: AtomicBool,
}

fn shell(app: &AppHandle) -> tauri::State<'_, Shell> {
    app.state::<Shell>()
}

/* ---------- page address ---------- */

fn encode(value: &str) -> String {
    value
        .bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => (b as char).to_string(),
            _ => format!("%{b:02X}"),
        })
        .collect()
}

fn hash(params: &[(&str, &str)]) -> String {
    params
        .iter()
        .filter(|(_, v)| !v.is_empty())
        .map(|(k, v)| format!("{k}={}", encode(v)))
        .collect::<Vec<_>>()
        .join("&")
}

fn is_engine_url(url: &Url, port: u16) -> bool {
    url.scheme() == "http" && url.host_str() == Some("127.0.0.1") && url.port() == Some(port)
}

/// Points the window at the engine with a fresh token. On the same origin only the address
/// fragment changes, so the page adopts the token without reloading.
fn open_page(app: &AppHandle, port: u16, token: &str, project: Option<String>) {
    let s = shell(app);
    let (project, task) = match s.pending.lock().unwrap().take() {
        Some((p, t)) => (Some(p), Some(t)),
        None => (project, None),
    };
    let fragment = hash(&[
        ("token", token),
        ("project", project.as_deref().unwrap_or("")),
        ("task", task.as_deref().unwrap_or("")),
    ]);
    let Some(w) = app.get_webview_window(MAIN) else { return };
    let same_origin = s.page_ready.load(Ordering::SeqCst) && w.url().is_ok_and(|u| is_engine_url(&u, port));
    if same_origin {
        let _ = w.eval(format!("location.hash = {}", serde_json::to_string(&format!("#{fragment}")).unwrap()));
    } else {
        s.page_ready.store(false, Ordering::SeqCst);
        let url: Url = format!("http://127.0.0.1:{port}/#{fragment}").parse().expect("engine url");
        let _ = w.navigate(url);
    }
}

/// Opens a project and task in the page (notification click).
fn goto(app: &AppHandle, project: String, task: String) {
    show_main(app);
    let s = shell(app);
    if s.page_ready.load(Ordering::SeqCst) {
        if let Some(w) = app.get_webview_window(MAIN) {
            let fragment = format!("#{}", hash(&[("project", &project), ("task", &task)]));
            let _ = w.eval(format!("location.hash = {}", serde_json::to_string(&fragment).unwrap()));
            return;
        }
    }
    *s.pending.lock().unwrap() = Some((project, task));
}

fn show_main(app: &AppHandle) {
    if let Some(w) = app.get_webview_window(MAIN) {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

/* ---------- engine ---------- */

/// Grants the page commands to this engine address, once per port.
fn grant(app: &AppHandle, port: u16) -> Result<(), String> {
    let s = shell(app);
    let mut granted = s.granted.lock().unwrap();
    if granted.contains(&port) {
        return Ok(());
    }
    let mut capability = CapabilityBuilder::new(format!("engine-page-{port}"))
        .remote(format!("http://127.0.0.1:{port}"))
        .local(false)
        .window(MAIN);
    for permission in PAGE_COMMANDS {
        capability = capability.permission(permission);
    }
    app.add_capability(capability).map_err(|e| e.to_string())?;
    granted.insert(port);
    Ok(())
}

#[derive(Deserialize)]
struct Projects {
    projects: Vec<ProjectState>,
}

#[derive(Deserialize)]
struct ProjectState {
    id: String,
    name: String,
    root: String,
    state: String,
    version: Option<i64>,
}

/// (Re)starts the engine with the current settings and points the page at it. With `expect`,
/// does nothing if another restart already happened since that generation.
fn start_engine(app: &AppHandle, open_root: Option<&Path>, expect: Option<u64>) -> Result<(), String> {
    let s = shell(app);
    let _guard = s.restart.lock().unwrap();
    if s.quitting.load(Ordering::SeqCst) {
        return Err("quitting".into());
    }
    if expect.is_some_and(|g| s.live.lock().unwrap().generation != g) {
        return Ok(());
    }
    let settings = s.settings.lock().unwrap().clone().ok_or("settings not loaded")?;
    let prefer = match s.live.lock().unwrap().port {
        0 => settings.port,
        p => Some(p),
    };
    let old = s.proc.lock().unwrap().take();
    s.live.lock().unwrap().alive = false;
    if let Some(old) = old {
        old.stop();
    }
    let mut proc = Proc::start(&s.paths, &settings, prefer)?;
    if s.quitting.load(Ordering::SeqCst) {
        proc.kill();
        return Err("quitting".into());
    }
    let (port, token) = (proc.port, proc.token.clone());
    if let Err(e) = grant(app, port) {
        proc.stop();
        return Err(e);
    }
    {
        let mut live = s.live.lock().unwrap();
        live.port = port;
        live.token = token.clone();
        live.generation += 1;
        live.alive = true;
    }
    *s.proc.lock().unwrap() = Some(proc);
    if settings.port != Some(port) {
        let mut guard = s.settings.lock().unwrap();
        if let Some(current) = guard.as_mut() {
            current.port = Some(port);
            let _ = current.save(&s.paths);
        }
    }
    let project = open_root.and_then(|root| {
        let root = root.to_string_lossy();
        engine::get::<Projects>(port, &token, "/api/projects")
            .ok()?
            .projects
            .into_iter()
            .find(|p| p.root == root)
            .map(|p| p.id)
    });
    open_page(app, port, &token, project);
    Ok(())
}

fn fatal(app: &AppHandle, error: String) {
    log(format!("fatal: {error}"));
    let s = shell(app);
    app.dialog()
        .message(text::engine_failed(&s.paths.engine_log.to_string_lossy()))
        .title(NAME)
        .kind(MessageDialogKind::Error)
        .blocking_show();
    s.quitting.store(true, Ordering::SeqCst);
    app.exit(1);
}

/// Loads settings, starts the engine, then restarts it whenever it exits unexpectedly or a
/// restart failed. A crash loop backs off up to 30 s.
fn supervise(app: AppHandle) {
    std::thread::spawn(move || {
        let s = shell(&app);
        match Settings::load(&s.paths) {
            Ok(settings) => *s.settings.lock().unwrap() = Some(settings),
            Err(e) => return fatal(&app, format!("settings: {e}")),
        }
        if let Err(e) = start_engine(&app, None, None) {
            return fatal(&app, e);
        }
        let mut delay = Duration::from_secs(1);
        loop {
            std::thread::sleep(Duration::from_millis(500));
            if s.quitting.load(Ordering::SeqCst) {
                return;
            }
            let generation = s.live.lock().unwrap().generation;
            let down = {
                let mut proc = s.proc.lock().unwrap();
                match proc.as_mut() {
                    Some(p) => match p.exited() {
                        Some(status) => Some(format!("exited ({status}) after {}s", p.started.elapsed().as_secs())),
                        None => {
                            if p.started.elapsed() > Duration::from_secs(60) {
                                delay = Duration::from_secs(1);
                            }
                            None
                        }
                    },
                    // A restart failed, or one is in progress (then `expect` below skips ours).
                    None => Some("not running".to_string()),
                }
            };
            let Some(why) = down else { continue };
            {
                let mut live = s.live.lock().unwrap();
                if live.generation == generation {
                    live.alive = false;
                }
            }
            if s.quitting.load(Ordering::SeqCst) {
                return;
            }
            log(format!("engine {why}; restarting in {}s", delay.as_secs()));
            std::thread::sleep(delay);
            delay = (delay * 2).min(Duration::from_secs(30));
            if let Err(e) = start_engine(&app, None, Some(generation)) {
                log(format!("engine restart failed: {e}"));
            }
        }
    });
}

fn stop_engine(app: &AppHandle) {
    let s = shell(app);
    s.quitting.store(true, Ordering::SeqCst);
    let proc = s.proc.lock().unwrap().take();
    if let Some(proc) = proc {
        proc.stop();
    }
}

/* ---------- attention: notifications and badge ---------- */

#[derive(Deserialize)]
struct Attention {
    items: Vec<Item>,
    running: usize,
}

#[derive(Deserialize)]
struct Item {
    key: String,
    kind: String,
    project: String,
    task_id: String,
    objective: String,
}

/// Remembers which attention keys were already announced, across restarts.
struct Notifier {
    path: PathBuf,
    seen: BTreeSet<String>,
    first: bool,
    // Keys covered by the summary notification still showing.
    summarized: BTreeSet<String>,
}

/// Same rule as the engine's attention route: only these projects contribute items.
fn readable(p: &ProjectState) -> bool {
    matches!(p.state.as_str(), "ready" | "busy") && p.version == Some(2)
}

/// Keys look like `kind:project:task:object`; project IDs contain no colon.
fn key_project(key: &str) -> &str {
    key.split(':').nth(1).unwrap_or("")
}

impl Notifier {
    fn load(path: PathBuf) -> Notifier {
        let seen = fs::read_to_string(&path).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
        Notifier { path, seen, first: true, summarized: BTreeSet::new() }
    }

    /// Works out what to announce and what to take back, and updates the record. Pure apart
    /// from the record file, so it can be tested without a notification center.
    fn plan<'a>(&mut self, items: &'a [Item], projects: &[ProjectState]) -> Plan<'a> {
        let readable: HashSet<&str> = projects.iter().filter(|p| readable(p)).map(|p| p.id.as_str()).collect();
        let configured: HashSet<&str> = projects.iter().map(|p| p.id.as_str()).collect();
        let current: BTreeSet<String> = items.iter().map(|i| i.key.clone()).collect();
        // A project that is briefly unreadable keeps its keys, so its items don't announce twice.
        let kept: BTreeSet<String> = self
            .seen
            .iter()
            .filter(|k| configured.contains(key_project(k)) && !readable.contains(key_project(k)))
            .cloned()
            .collect();
        let gone: Vec<String> = self.seen.iter().filter(|k| !current.contains(*k) && !kept.contains(*k)).cloned().collect();
        let fresh: Vec<&Item> = items.iter().filter(|i| !self.seen.contains(&i.key)).collect();
        let summarize = fresh.len() > 3 || (self.first && fresh.len() > 1);
        self.first = false;
        let mut remove = gone.clone();
        if summarize {
            self.summarized = fresh.iter().map(|i| i.key.clone()).collect();
        } else if !self.summarized.is_empty() {
            self.summarized.retain(|k| current.contains(k));
            if self.summarized.is_empty() {
                remove.push("summary".into());
            }
        }
        let next: BTreeSet<String> = current.into_iter().chain(kept).collect();
        if next != self.seen {
            self.seen = next;
            let tmp = self.path.with_extension("json.tmp");
            if fs::write(&tmp, serde_json::to_vec(&self.seen).unwrap()).is_ok() {
                let _ = fs::rename(&tmp, &self.path);
            }
        }
        Plan { fresh, summarize, gone, remove }
    }

    fn update(&mut self, items: &[Item], projects: &[ProjectState]) {
        let plan = self.plan(items, projects);
        for item in &plan.fresh {
            log(format!("attention new: {}", item.key));
        }
        for key in &plan.gone {
            log(format!("attention resolved: {key}"));
        }
        #[cfg(target_os = "macos")]
        if notify::available() {
            notify::remove(&plan.remove);
            if plan.summarize {
                let sep = if text::zh() { "、" } else { ", " };
                let body = plan.fresh.iter().take(3).map(|i| i.objective.as_str()).collect::<Vec<_>>().join(sep);
                let first = plan.fresh[0];
                notify::post("summary", &text::summary(plan.fresh.len()), None, &body, &first.project, &first.task_id);
            } else {
                for item in &plan.fresh {
                    let subtitle = (projects.len() > 1)
                        .then(|| projects.iter().find(|p| p.id == item.project).map_or("", |p| p.name.as_str()));
                    notify::post(&item.key, text::kind(&item.kind), subtitle, &item.objective, &item.project, &item.task_id);
                }
            }
        }
        #[cfg(not(target_os = "macos"))]
        let _ = projects;
    }
}

struct Plan<'a> {
    fresh: Vec<&'a Item>,
    summarize: bool,
    gone: Vec<String>,
    // Notification IDs to take out of Notification Center.
    remove: Vec<String>,
}

fn refresh_attention(app: &AppHandle, port: u16, token: &str, notifier: &mut Notifier) -> Result<(), String> {
    // Project states are read on both sides of the attention read; a project counts as
    // readable only if it was readable both times, so a project that became readable in
    // between cannot look as if its items were all resolved.
    let before: Projects = engine::get(port, token, "/api/projects")?;
    let attention: Attention = engine::get(port, token, "/api/attention")?;
    let mut projects: Projects = engine::get(port, token, "/api/projects")?;
    for p in &mut projects.projects {
        if !before.projects.iter().any(|b| b.id == p.id && readable(b)) {
            p.state = "unavailable".into();
        }
    }
    let s = shell(app);
    s.running.store(attention.running, Ordering::SeqCst);
    if let Some(w) = app.get_webview_window(MAIN) {
        let n = attention.items.len() as i64;
        let _ = w.set_badge_count((n > 0).then_some(n));
    }
    notifier.update(&attention.items, &projects.projects);
    Ok(())
}

/// Follows the engine's change stream and refreshes attention on every change.
fn watch_attention(app: AppHandle) {
    std::thread::spawn(move || {
        let s = shell(&app);
        let mut notifier = Notifier::load(s.paths.notified.clone());
        loop {
            if s.quitting.load(Ordering::SeqCst) {
                return;
            }
            let (port, token, generation, alive) = {
                let live = s.live.lock().unwrap();
                (live.port, live.token.clone(), live.generation, live.alive)
            };
            // Wait out restarts instead of logging a refused connection every second.
            if port == 0 || !alive {
                std::thread::sleep(Duration::from_millis(200));
                continue;
            }
            let current = || !s.quitting.load(Ordering::SeqCst) && s.live.lock().unwrap().generation == generation;
            let result = engine::follow_events(port, &token, current, || {
                if let Err(e) = refresh_attention(&app, port, &token, &mut notifier) {
                    log(format!("attention: {e}"));
                }
            });
            if let Err(e) = result {
                if current() {
                    log(format!("events: {e}"));
                }
            }
            if current() {
                std::thread::sleep(Duration::from_secs(1));
            }
        }
    });
}

/* ---------- page commands ---------- */

fn choose_folder(app: &AppHandle, title: &str, start: Option<&str>) -> Option<PathBuf> {
    show_main(app);
    let mut dialog = app.dialog().file().set_title(title).set_can_create_directories(true);
    if let Some(dir) = start.map(Path::new).filter(|p| p.is_absolute() && p.is_dir()) {
        dialog = dialog.set_directory(dir);
    }
    if let Some(w) = app.get_webview_window(MAIN) {
        dialog = dialog.set_parent(&w);
    }
    dialog.blocking_pick_folder().and_then(|p| p.into_path().ok())
}

#[tauri::command]
async fn pick_folder(app: AppHandle, start: Option<String>) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        choose_folder(&app, text::pick_destination_title(), start.as_deref()).map(|p| p.to_string_lossy().into_owned())
    })
    .await
    .map_err(|e| e.to_string())
}

/// Replaces the project list and restarts the engine; restores the old list (and its engine)
/// if the new one does not start, so one bad folder cannot leave the app without an engine.
fn change_projects(app: &AppHandle, projects: Vec<PathBuf>, open_root: Option<&Path>) -> Result<(), String> {
    let s = shell(app);
    let previous = {
        let mut guard = s.settings.lock().unwrap();
        let st = guard.as_mut().ok_or("settings not loaded")?;
        let previous = std::mem::replace(&mut st.projects, projects);
        st.save(&s.paths).map_err(|e| e.to_string())?;
        previous
    };
    match start_engine(app, open_root, None) {
        Ok(()) => Ok(()),
        Err(e) => {
            log(format!("engine did not start with the new project list ({e}); restoring the old one"));
            {
                let mut guard = s.settings.lock().unwrap();
                if let Some(st) = guard.as_mut() {
                    st.projects = previous;
                    let _ = st.save(&s.paths);
                }
            }
            if let Err(e2) = start_engine(app, None, None) {
                log(format!("engine restart with the old project list failed: {e2}"));
            }
            Err(e)
        }
    }
}

/// Asks for a folder and adds it as a project (initializing empty state if it has none).
/// The page cannot name a path itself; only the system picker chooses.
fn add_project_flow(app: &AppHandle) -> Result<Option<String>, String> {
    let Some(chosen) = choose_folder(app, text::add_project_title(), None) else { return Ok(None) };
    let root = fs::canonicalize(&chosen).map_err(|e| e.to_string())?;
    let s = shell(app);
    let mut projects = s.settings.lock().unwrap().as_ref().ok_or("settings not loaded")?.projects.clone();
    if projects.contains(&root) {
        start_engine(app, Some(&root), None)?;
    } else {
        if !root.join("state").join("workflow.sqlite3").exists() {
            s.paths.engine_cli(&["init"], &root)?;
        }
        projects.push(root.clone());
        change_projects(app, projects, Some(&root))?;
        log(format!("project added: {}", root.display()));
    }
    Ok(Some(root.to_string_lossy().into_owned()))
}

#[tauri::command]
async fn add_project(app: AppHandle) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        add_project_flow(&app).map_err(|e| {
            log(format!("add project failed: {e}"));
            text::add_failed().to_string()
        })
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Forgets a project. Its folder and data stay where they are. `root` is the path the engine
/// reports, which is canonical like the stored one.
#[tauri::command]
async fn remove_project(app: AppHandle, root: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let s = shell(&app);
        let target = PathBuf::from(&root);
        let mut projects = s.settings.lock().unwrap().as_ref().ok_or("settings not loaded")?.projects.clone();
        if projects.len() < 2 || !projects.contains(&target) {
            return Err("cannot remove this project".to_string());
        }
        projects.retain(|p| p != &target);
        change_projects(&app, projects, None)?;
        log(format!("project removed: {root}"));
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}

/* ---------- menu ---------- */

fn menu(app: &AppHandle) -> tauri::Result<Menu<Wry>> {
    let sep = || PredefinedMenuItem::separator(app);
    let about = AboutMetadata {
        name: Some(NAME.into()),
        version: Some(app.package_info().version.to_string()),
        ..Default::default()
    };
    let app_menu = Submenu::with_items(app, NAME, true, &[
        &PredefinedMenuItem::about(app, Some(&text::about(NAME)), Some(about))?,
        &sep()?,
        &MenuItem::with_id(app, "settings", text::settings(), true, Some("CmdOrCtrl+,"))?,
        &sep()?,
        &PredefinedMenuItem::services(app, Some(text::services()))?,
        &sep()?,
        &PredefinedMenuItem::hide(app, Some(&text::hide(NAME)))?,
        &PredefinedMenuItem::hide_others(app, Some(text::hide_others()))?,
        &PredefinedMenuItem::show_all(app, Some(text::show_all()))?,
        &sep()?,
        &PredefinedMenuItem::quit(app, Some(&text::quit(NAME)))?,
    ])?;
    let file = Submenu::with_items(app, text::file(), true, &[
        &MenuItem::with_id(app, "add_project", text::add_project_menu(), true, Some("CmdOrCtrl+O"))?,
        &sep()?,
        &PredefinedMenuItem::close_window(app, Some(text::close_window()))?,
    ])?;
    let edit = Submenu::with_items(app, text::edit(), true, &[
        &PredefinedMenuItem::undo(app, Some(text::undo()))?,
        &PredefinedMenuItem::redo(app, Some(text::redo()))?,
        &sep()?,
        &PredefinedMenuItem::cut(app, Some(text::cut()))?,
        &PredefinedMenuItem::copy(app, Some(text::copy()))?,
        &PredefinedMenuItem::paste(app, Some(text::paste()))?,
        &PredefinedMenuItem::select_all(app, Some(text::select_all()))?,
    ])?;
    let window = Submenu::with_id_and_items(app, WINDOW_SUBMENU_ID, text::window(), true, &[
        &PredefinedMenuItem::minimize(app, Some(text::minimize()))?,
        &PredefinedMenuItem::maximize(app, Some(text::zoom()))?,
    ])?;
    Menu::with_items(app, &[&app_menu, &file, &edit, &window])
}

fn on_menu(app: &AppHandle, id: &str) {
    match id {
        "settings" => {
            show_main(app);
            if let Some(w) = app.get_webview_window(MAIN) {
                let _ = w.eval("document.getElementById('settings')?.click()");
            }
        }
        "add_project" => {
            if shell(app).settings.lock().unwrap().is_none() {
                return;
            }
            let app = app.clone();
            std::thread::spawn(move || {
                if let Err(e) = add_project_flow(&app) {
                    log(format!("add project failed: {e}"));
                    app.dialog().message(text::add_failed()).title(NAME).kind(MessageDialogKind::Warning).blocking_show();
                }
            });
        }
        _ => {}
    }
}

/* ---------- app ---------- */

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .menu(menu)
        .on_menu_event(|app, event| on_menu(app, event.id().as_ref()))
        .invoke_handler(tauri::generate_handler![pick_folder, add_project, remove_project])
        .setup(|app| {
            let handle = app.handle().clone();
            let path = app.path();
            let paths = Paths::new(path.app_data_dir()?, path.app_log_dir()?, path.resource_dir()?)?;
            log(format!("{NAME} {} starting", app.package_info().version));
            app.manage(Shell {
                paths,
                settings: Mutex::new(None),
                proc: Mutex::new(None),
                live: Mutex::new(Live::default()),
                restart: Mutex::new(()),
                granted: Mutex::new(HashSet::new()),
                pending: Mutex::new(None),
                page_ready: AtomicBool::new(false),
                running: AtomicUsize::new(0),
                focused: AtomicBool::new(false),
                quitting: AtomicBool::new(false),
            });

            let nav = handle.clone();
            let load = handle.clone();
            WebviewWindowBuilder::new(app, MAIN, WebviewUrl::App("index.html".into()))
                .title(NAME)
                .inner_size(1280.0, 820.0)
                .min_inner_size(900.0, 600.0)
                // Only the placeholder page and the current engine address may load here.
                .on_navigation(move |url| {
                    let s = shell(&nav);
                    let (port, alive) = {
                        let live = s.live.lock().unwrap();
                        (live.port, live.alive)
                    };
                    let ok = url.scheme() == "tauri" || url.as_str() == "about:blank" || (alive && is_engine_url(url, port));
                    if !ok {
                        log(format!("navigation blocked: {url}"));
                    }
                    ok
                })
                .on_new_window(|url, _| {
                    log(format!("new window blocked: {url}"));
                    NewWindowResponse::Deny
                })
                .on_page_load(move |_, payload| {
                    let s = shell(&load);
                    let port = s.live.lock().unwrap().port;
                    if payload.event() == PageLoadEvent::Finished && is_engine_url(payload.url(), port) {
                        s.page_ready.store(true, Ordering::SeqCst);
                        let pending = s.pending.lock().unwrap().take();
                        if let Some((project, task)) = pending {
                            goto(&load, project, task);
                        }
                    }
                })
                .build()?;

            #[cfg(target_os = "macos")]
            {
                if notify::available() {
                    let (click, front) = (handle.clone(), handle.clone());
                    notify::init(
                        move |project, task| {
                            let app = click.clone();
                            let _ = click.run_on_main_thread(move || goto(&app, project, task));
                        },
                        move || shell(&front).focused.load(Ordering::SeqCst),
                    );
                } else {
                    log("no app bundle; notifications are off");
                }
                let (count, stop) = (handle.clone(), handle.clone());
                let installed = quit::install(
                    move || shell(&count).running.load(Ordering::SeqCst),
                    move || stop_engine(&stop),
                    log,
                );
                log(format!("quit confirmation installed={installed}"));
            }

            supervise(handle.clone());
            watch_attention(handle);
            Ok(())
        })
        .on_window_event(|window, event| match event {
            // Closing the window only hides it; work and notifications carry on.
            WindowEvent::CloseRequested { api, .. } => {
                if !shell(window.app_handle()).quitting.load(Ordering::SeqCst) {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
            WindowEvent::Focused(focused) => shell(window.app_handle()).focused.store(*focused, Ordering::SeqCst),
            _ => {}
        })
        .build(tauri::generate_context!())
        .expect("build app")
        .run(|app, event| match event {
            // Only a destroyed last window gets here without a code; keep running in the Dock.
            RunEvent::ExitRequested { api, code: None, .. } => api.prevent_exit(),
            RunEvent::Reopen { .. } => show_main(app),
            RunEvent::Exit => {
                log("exit");
                stop_engine(app);
            }
            _ => {}
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fragment_encoding() {
        assert_eq!(hash(&[("token", "a-b_c"), ("project", ""), ("task", "T 1/é")]), "token=a-b_c&task=T%201%2F%C3%A9");
    }

    #[test]
    fn engine_url_is_exact() {
        let ok: Url = "http://127.0.0.1:5000/#x".parse().unwrap();
        assert!(is_engine_url(&ok, 5000));
        assert!(!is_engine_url(&ok, 5001));
        assert!(!is_engine_url(&"http://localhost:5000/".parse().unwrap(), 5000));
        assert!(!is_engine_url(&"https://127.0.0.1:5000/".parse().unwrap(), 5000));
        assert!(!is_engine_url(&"http://127.0.0.1.evil.com:5000/".parse().unwrap(), 5000));
    }

    fn item(key: &str) -> Item {
        let project = key_project(key).to_string();
        Item { key: key.into(), kind: "paused".into(), project, task_id: "T".into(), objective: "o".into() }
    }

    fn project(id: &str, state: &str) -> ProjectState {
        ProjectState { id: id.into(), name: id.into(), root: format!("/{id}"), state: state.into(), version: Some(2) }
    }

    fn notifier() -> Notifier {
        let path = std::env::temp_dir().join(format!("awf-notified-{}-{:?}.json", std::process::id(), std::thread::current().id()));
        let _ = fs::remove_file(&path);
        Notifier::load(path)
    }

    fn keys(plan: &Plan) -> Vec<String> {
        plan.fresh.iter().map(|i| i.key.clone()).collect()
    }

    #[test]
    fn announces_once_and_takes_back_resolved() {
        let mut n = notifier();
        let ps = [project("a", "ready")];
        let one = [item("paused:a:T:1")];
        let plan = n.plan(&one, &ps);
        assert_eq!(keys(&plan), ["paused:a:T:1"]);
        assert!(!plan.summarize);
        assert!(n.plan(&one, &ps).fresh.is_empty(), "same item again");
        let plan = n.plan(&[], &ps);
        assert_eq!(plan.gone, ["paused:a:T:1"]);
        assert_eq!(plan.remove, ["paused:a:T:1"]);
        // It may come back later; then it is new again.
        assert_eq!(keys(&n.plan(&one, &ps)), ["paused:a:T:1"]);
    }

    #[test]
    fn record_survives_restart() {
        let mut n = notifier();
        let ps = [project("a", "ready")];
        let items = [item("paused:a:T:1"), item("paused:a:T:2")];
        n.plan(&items, &ps);
        let mut again = Notifier::load(n.path.clone());
        assert!(again.plan(&items, &ps).fresh.is_empty());
        let _ = fs::remove_file(&n.path);
    }

    #[test]
    fn summary_on_launch_and_bursts_and_its_removal() {
        let mut n = notifier();
        let ps = [project("a", "ready")];
        let two = [item("paused:a:T:1"), item("paused:a:T:2")];
        let plan = n.plan(&two, &ps);
        assert!(plan.summarize, "several items at launch");
        assert!(n.plan(&two[..1], &ps).remove.iter().all(|r| r != "summary"), "one still open");
        assert!(n.plan(&[], &ps).remove.iter().any(|r| r == "summary"), "all resolved");
        let four: Vec<Item> = (1..=4).map(|i| item(&format!("paused:a:T:{i}"))).collect();
        assert!(n.plan(&four, &ps).summarize, "burst of four");
        let mut m = notifier();
        m.plan(&[], &ps);
        assert!(!m.plan(&two, &ps).summarize, "two after launch are posted one by one");
    }

    #[test]
    fn unreadable_project_keeps_its_items() {
        let mut n = notifier();
        let items = [item("paused:a:T:1")];
        n.plan(&items, &[project("a", "ready")]);
        let plan = n.plan(&[], &[project("a", "unavailable")]);
        assert!(plan.gone.is_empty() && plan.remove.is_empty());
        assert!(n.plan(&items, &[project("a", "ready")]).fresh.is_empty(), "not announced twice");
        // A project removed from settings forgets its items.
        assert_eq!(n.plan(&[], &[project("b", "ready")]).gone, ["paused:a:T:1"]);
    }

    #[test]
    fn key_project_part() {
        assert_eq!(key_project("paused:proj-abc123:TASK-1:42"), "proj-abc123");
        assert_eq!(key_project("bad"), "");
    }
}
