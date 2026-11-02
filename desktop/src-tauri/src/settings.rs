//! Where the shell keeps its few files, and the settings it passes to the engine.
//!
//! Settings (`settings.json` in the app data folder) hold the project folders, the identity
//! recorded on human actions, and the last engine port. Reusing the port keeps the page's
//! origin, and with it the page's saved language and last project, stable across launches.

use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

pub struct Paths {
    pub data: PathBuf,
    pub python: PathBuf,
    pub settings: PathBuf,
    pub notified: PathBuf,
    pub engine_log: PathBuf,
    pub shell_log: PathBuf,
}

impl Paths {
    pub fn new(data: PathBuf, logs: PathBuf, resources: PathBuf) -> std::io::Result<Self> {
        fs::create_dir_all(&data)?;
        fs::create_dir_all(&logs)?;
        let paths = Paths {
            python: resources.join("python/bin/python3.12"),
            settings: data.join("settings.json"),
            notified: data.join("notified.json"),
            engine_log: logs.join("engine.log"),
            shell_log: logs.join("shell.log"),
            data,
        };
        for log in [&paths.engine_log, &paths.shell_log] {
            rotate(log);
        }
        let _ = LOG.set(paths.shell_log.clone());
        Ok(paths)
    }

    /// Runs the bundled engine CLI once (used for `init`).
    pub fn engine_cli(&self, args: &[&str], root: &Path) -> Result<(), String> {
        let out = Command::new(&self.python)
            .args(["-I", "-B", "-m", "agent_workflow"])
            .args(args)
            .arg("--root")
            .arg(root)
            .current_dir(&self.data)
            .stdin(Stdio::null())
            .output()
            .map_err(|e| e.to_string())?;
        if out.status.success() {
            Ok(())
        } else {
            Err(format!("{}: {}", out.status, String::from_utf8_lossy(&out.stderr).trim()))
        }
    }
}

/// Keeps one previous log so a crash loop cannot fill the disk.
fn rotate(log: &Path) {
    if fs::metadata(log).is_ok_and(|m| m.len() > 5 * 1024 * 1024) {
        let _ = fs::rename(log, log.with_extension("log.1"));
    }
}

static LOG: OnceLock<PathBuf> = OnceLock::new();

pub fn log(line: impl AsRef<str>) {
    let line = format!("{} {}", utc_now(), line.as_ref());
    if let Some(path) = LOG.get() {
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(f, "{line}");
        }
    }
    eprintln!("{line}");
}

fn utc_now() -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    let (days, rem) = (secs.div_euclid(86_400), secs.rem_euclid(86_400));
    // Civil date from days since 1970-01-01 (H. Hinnant's algorithm).
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!("{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z", rem / 3600, rem % 3600 / 60, rem % 60)
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Settings {
    pub me: String,
    pub projects: Vec<PathBuf>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub port: Option<u16>,
}

impl Settings {
    /// Reads settings, creating them on first launch with one empty project in the app data
    /// folder. Nothing outside the app's own folders is touched until the user adds a project.
    pub fn load(paths: &Paths) -> Result<Settings, String> {
        let existing = fs::read_to_string(&paths.settings).ok().and_then(|text| {
            serde_json::from_str::<Settings>(&text)
                .map_err(|e| {
                    log(format!("settings unreadable ({e}); keeping a copy and starting over"));
                    let _ = fs::rename(&paths.settings, paths.settings.with_extension("json.broken"));
                })
                .ok()
        });
        let mut settings = existing.unwrap_or_else(|| Settings { me: default_identity(), projects: vec![], port: None });
        let mut changed = !paths.settings.exists();
        if !valid_identity(&settings.me) {
            settings.me = default_identity();
            changed = true;
        }
        // Match the engine's resolved roots, so add and remove compare like with like.
        let mut seen = std::collections::HashSet::new();
        let normalized: Vec<PathBuf> = settings
            .projects
            .iter()
            .map(|p| fs::canonicalize(p).unwrap_or_else(|_| p.clone()))
            .filter(|p| seen.insert(p.clone()))
            .collect();
        if normalized != settings.projects {
            settings.projects = normalized;
            changed = true;
        }
        if settings.projects.is_empty() {
            let root = paths.data.join("projects").join(crate::text::default_project_name());
            fs::create_dir_all(&root).map_err(|e| e.to_string())?;
            let root = fs::canonicalize(&root).map_err(|e| e.to_string())?;
            if !root.join("state/workflow.sqlite3").exists() {
                paths.engine_cli(&["init"], &root)?;
            }
            settings.projects.push(root);
            changed = true;
        }
        if changed {
            settings.save(paths).map_err(|e| e.to_string())?;
        }
        Ok(settings)
    }

    pub fn save(&self, paths: &Paths) -> std::io::Result<()> {
        let tmp = paths.settings.with_extension("json.tmp");
        fs::write(&tmp, serde_json::to_vec_pretty(self).expect("settings serialize"))?;
        fs::rename(tmp, &paths.settings)
    }
}

/// `human:` plus the login name, first letter capitalized (`alex` → `human:Alex`).
pub fn default_identity() -> String {
    let login = std::env::var("USER")
        .ok()
        .or_else(|| std::env::var("HOME").ok().and_then(|h| Path::new(&h).file_name().map(|n| n.to_string_lossy().into_owned())))
        .unwrap_or_default();
    let clean: String = login.chars().filter(|c| c.is_ascii_alphanumeric() || "._-".contains(*c)).take(63).collect();
    let mut chars = clean.chars();
    match chars.next() {
        Some(first) => format!("human:{}{}", first.to_ascii_uppercase(), chars.as_str()),
        None => "human:local".into(),
    }
}

/// Same rule as the engine: `^human:\S.{0,63}$`.
pub fn valid_identity(me: &str) -> bool {
    let Some(name) = me.strip_prefix("human:") else { return false };
    let mut chars = name.chars();
    match chars.next() {
        Some(first) if !first.is_whitespace() => {
            let rest: Vec<char> = chars.collect();
            rest.len() <= 63 && !rest.iter().any(|c| matches!(c, '\n' | '\r'))
        }
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identity_rule_matches_engine() {
        assert!(valid_identity("human:Alex"));
        assert!(valid_identity("human:x"));
        assert!(valid_identity(&format!("human:a{}", "b".repeat(63))));
        assert!(!valid_identity(&format!("human:a{}", "b".repeat(64))));
        assert!(!valid_identity("human:"));
        assert!(!valid_identity("human: x"));
        assert!(!valid_identity("owner:x"));
        assert!(!valid_identity("human:a\nb"));
    }

    #[test]
    fn default_identity_is_valid() {
        assert!(valid_identity(&default_identity()));
    }

    #[test]
    fn utc_format() {
        assert_eq!(utc_now().len(), 20);
    }
}
