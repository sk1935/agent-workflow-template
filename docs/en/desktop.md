# Desktop app (Agent Studio)

[简体中文](../zh-CN/desktop.md) · [Documentation map](README.md)

Agent Studio is the decision desk from [Operations](operations.md#local-studio) packaged as
a macOS app. It bundles its own Python and runs the same `agent-workflow studio` engine, so
nothing needs to be installed. Closing the window keeps it running; you get a system
notification when something needs you, and the Dock icon shows how many items are waiting.

This release is for Apple silicon Macs on macOS 12 or later. The app is not signed with a
Developer ID, so macOS asks once before the first launch.

## Install

1. Open `Agent-Studio-<version>-macos-arm64.dmg` and drag **Agent Studio** to **Applications**.
2. Open it from Applications. macOS says it cannot verify the developer; click **Done**.
3. Open **System Settings → Privacy & Security**, scroll to the message about Agent Studio,
   and click **Open Anyway**, then confirm. This is needed only once per downloaded copy.
4. Allow notifications when asked.

Each build comes with `<dmg>.sha256`; compare it with `shasum -a 256 <dmg>` if you
downloaded the file from somewhere other than the project's release page.

## First launch

The first launch creates one empty project in the app's own folder and opens it. No demo
data is added and no other folder is touched. Your identity on every decision is
`human:<login name>`; it is set in `settings.json` (see below).

## Projects

![Settings with two projects](../images/desktop/settings-en-light.webp)

- **Add a project:** **File → Add Project…** (⌘O), or **Add project…** in Settings. Pick a
  folder in the system dialog. A folder without state gets empty version 2 state; a folder
  that already holds a project is opened as it is. A version 1 project shows the
  "Upgrade (backs up first)" button.
- **Remove a project:** **Remove** in Settings. Only the app forgets it; the folder and its
  data stay where they are.
- Only one studio can write to a project at a time. If a terminal `agent-workflow studio`
  already holds a project, the app shows it as read-only.

macOS may ask once whether Agent Studio can access a folder in Documents, Desktop, or
Downloads. The question can come back after the app is replaced by a new build, because
the app is ad-hoc signed.

## New tasks

![New task with the folder picker](../images/desktop/newtask-zh-light.webp)

**Choose…** next to the delivery folder opens the system folder picker. You can still type an
absolute path.

## Notifications and the Dock badge

- One notification for each new item that needs you: authorize delivery, a question, output
  to review, a blocked or unconfirmed delivery, feedback to handle, a task waiting for input,
  or a paused task. Several new items at once, and items that appeared while the app was not
  running, arrive as a single summary.
- Clicking a notification opens that project and task.
- While the window is in front, new items go to Notification Center without a banner; the
  inbox already shows them.
- The Dock badge is the number of items in the inbox across all projects.
- An item is announced once. The record of announced items lives in `notified.json`, so a
  restart does not repeat them. When an item is resolved, its notification is removed.
- Focus modes (Do Not Disturb, Sleep) hold banners back as for any app.

## Closing and quitting

- Closing the window only hides it. Click the Dock icon to bring it back.
- **⌘Q** stops the engine and quits. If a run is in progress, the app asks first.
- If the engine stops unexpectedly, the app restarts it and the window reconnects by itself.

## Files

| What | Where |
|---|---|
| Settings (`me`, `projects`, last `port`) | `~/Library/Application Support/dev.agentworkflow.studio/settings.json` |
| Announced items | `~/Library/Application Support/dev.agentworkflow.studio/notified.json` |
| Default project | `~/Library/Application Support/dev.agentworkflow.studio/projects/` |
| App log | `~/Library/Logs/dev.agentworkflow.studio/shell.log` |
| Engine log (stderr) | `~/Library/Logs/dev.agentworkflow.studio/engine.log` |

Quit the app before editing `settings.json`. To change your identity, set `me` to
`human:<name>` (no leading space, at most 64 characters after `human:`).

## How it is put together

- The shell is Tauri 2 (`desktop/src-tauri/`). It starts
  `python3.12 -I -B -m agent_workflow studio --handshake --port 0 --me … --root …` from the
  app bundle, reads the port and token from the first line, and opens
  `http://127.0.0.1:<port>/#token=…` in its window. It reuses the last port when free, so the
  page keeps its saved language and project.
- The page is the same `src/agent_workflow/web/` that `agent-workflow studio` serves to a
  browser. Inside the app it gets three shell commands: pick a folder, add a project, remove
  a project. They are granted at runtime only to the current engine address in the main
  window, and the add command takes no path from the page; only the system picker chooses.
  All other Tauri commands are refused. The window cannot navigate anywhere else or open new
  windows.
- The shell follows `/api/events` and reads `/api/attention` after each change to post
  notifications and set the badge. It has no business logic and never opens SQLite.

## Build from source

Requirements: macOS on Apple silicon, Xcode command line tools, Rust (stable), Node.js 20+.

```bash
cd desktop
npm ci
./scripts/build-dmg.sh      # app + dist/Agent-Studio-<version>-macos-arm64.dmg
```

`build-dmg.sh` runs `tauri build`, which first runs `scripts/bundle-engine.sh`: it downloads a
pinned python-build-standalone 3.12 (checked by SHA-256, cached in
`~/Library/Caches/agent-studio-build`), removes what the engine does not load, and installs
`agent_workflow` into it. The dmg is made with `hdiutil`, so the build never asks to control
Finder.

CI builds the dmg on pull requests that change `desktop/`, and a `desktop-v*` tag turns the
build into a draft GitHub release.
