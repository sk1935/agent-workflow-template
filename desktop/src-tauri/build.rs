fn main() {
    // Declaring the app's commands turns on access control for them: the page gets only what
    // the shell grants at runtime (see `grant` in lib.rs).
    let manifest = tauri_build::AppManifest::new().commands(&["pick_folder", "add_project", "remove_project"]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest)).expect("tauri build");
}
