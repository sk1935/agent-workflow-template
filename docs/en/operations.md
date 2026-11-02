# Operations and recovery

[简体中文](../zh-CN/operations.md)

## Inspect before acting

Run `agent-workflow show TASK-DEMO --root .` to inspect the task, ordered events,
requirements, runs, outputs, approvals, and deliveries. Worker lease tokens are
omitted. Inspect actual files before claiming work is complete. Use the approved
file identity instead of the newest filename or most recent process.

| Observation | Next action |
|---|---|
| Queued request | Runner may claim it if task revision and resources still match |
| Running with live lease | Continue or heartbeat; a second run cannot claim the task |
| Expired lease | Inspect actual worker and saved files; do not assume it stopped |
| Review | Owner reads output and decides rework or approval |
| Sending/uncertain | Reconcile receiver evidence; do not blindly resend |
| Waiting for input | Keep exact gap and source; owner verifies arrival before resume |

## Local viewer

After running the demo, start the viewer against the same root:

```bash
agent-workflow serve --root .
```

Open `http://127.0.0.1:8765/`. The default binding is accessible only on this machine.
`--port` changes the port; `--host` changes the binding. Keep the loopback address
for local use. Press Ctrl-C to stop. If `state/workflow.sqlite3` is missing, startup
fails with a reminder to run `demo`; the viewer does not create a database.

![Viewer: a running task, the worker is thinking](../images/viewer/running-light.webp)


The service accepts GET and HEAD only. Each request opens its own read-only SQLite
connection. It displays facts without changing state or making owner decisions.
JSON endpoints are `/api/tasks`, `/api/tasks/<task_id>`,
`/api/tasks/<task_id>/artifacts/<artifact_id>`, and `/api/meta`. Run tokens are omitted.
Artifact responses include `intact` and `size`; text previews over 1 MiB are truncated
and marked `truncated`. File access stays inside `workspace/` for artifacts and the
package's `web/` directory for static assets. Without `web/index.html`, the home page
shows a plain-text placeholder.

The store uses SQLite WAL mode, so even a read-only connection needs write access to
`state/` for the `-wal` and `-shm` side files. Point the viewer at a writable copy when
the state directory is read-only. The viewer accepts only loopback `Host` headers.

## Recovery

The demo closes and reopens its database between execution rounds. For an interrupted
run, the owner first checks saved work and confirms the old worker stopped. Then
`recover_expired(..., confirmed_stopped=True, evidence=...)` invalidates that local
execution and releases its resource. Queue a new request with a new identity.
The previous worker's token is rejected by the store. External workers must also
honor authorization at their actual side-effect boundary.

A crash after `begin_send` leaves `sending`; treat it as unresolved. Matching
destination/content evidence can confirm it. `not_sent` is only for evidence that
the irreversible send did not happen. The same delivery may then be retried.
Late confirmation of an old revision records history without completing new work.

## Context and runtime renewal

A runtime adapter should keep a short handoff: current objective, effective
requirements, actual file paths/versions, completed checks, key decisions and
sources, unresolved questions, and next action. Record provider/account/session
and manual/configuration revisions. New sessions read the handoff and actual files.
Manual changes reach existing sessions through a versioned update, not an assumed
automatic reload. These runtime mechanisms are specified, not implemented here.

## Backup and upgrades

Storage version 2 is enforced. New roots can be initialized with
`agent-workflow init --root <root>`. Existing v1 state is refused with an explicit
`agent-workflow migrate --root <root>` instruction; opening never upgrades it.
A version-0 file with no tables can be initialized by `Store(root)` or `init`; both
recheck under a write lock. Existing-only opens and migrate instead point to `init`.
Version 0 with any table remains unsupported, and init refuses initialized databases.
Stop old writer processes before migration: old code checks the version only on open.
The migration holds a write lock throughout. Before any writes, a separate read-only
connection backs up the committed v1 database with SQLite's backup API. The backup is
validated for integrity, version, and table counts before the locked connection upgrades.
Backups are named `state/backups/workflow-v1-<UTC timestamp>.sqlite3`; collisions get a
numeric suffix, never an overwrite. Failure rolls back and removes the incomplete backup.
Version 2 migration is a no-op. Unknown versions remain refused. The workspace is not
changed; copy it separately while writers are stopped. Test restoration in another root.
Role manuals stay versioned and bilingual. Retention requires human policy and resolved
obligations.

## Budgets and observability

The reference enforces a per-task submitted-run limit; cancelled attempts still
count. Real deployments additionally track authorized spend, elapsed time, active
resource use, quota query outcomes, and due times. Surface facts to the responsible
role; ordinary recovery logs do not need to become notifications. Keep credentials
and private message text out of shared diagnostics.

## Derived attention

`attention` computes authorization, questions, owner review, blocked/unresolved delivery,
received inputs, waiting-input gaps, and pauses from persisted facts. Cancelled tasks
produce only `check_delivery` items for unresolved sends; all other kinds are suppressed.
Blocked-delivery items require an approved task, and retry actions additionally require
an intact output. Keys bind kind, project, task, and object, so restarting does not
change their identities. Items sort by kind then time. `allowed` offers human actions
from the same facts; it is guidance, not permission to bypass Store checks. A busy
project offers no actions. The [desktop app](desktop.md) turns new keys into system
notifications and a Dock badge; the engine itself sends none.

## Local studio

Start `agent-workflow studio --root <project> --me human:local`. Repeat `--root` for
multiple projects. Without a root it uses the current directory. The default address
is `127.0.0.1:8766`; keep the binding local. `--host` and `--port` choose the binding.
The printed URL contains a fresh token in its fragment. Treat it as a local secret.
All `/api/*` requests require `X-Engine-Token`. Static files do not require a token.
POST requires JSON, a Content-Length, and at most 256 KB. If Origin is present it must
be `http://127.0.0.1:<port>` or `http://localhost:<port>`. No CORS headers are returned.
Host validation follows the viewer whitelist. Request URLs are not logged.
Studio and the viewer reject relative paths, repeated or encoded slash separators,
and empty path segments. Authentication and routing share the validated path segments.
`--me` is the human identity for every write; identity assertions in bodies are ignored.
The API supports new tasks, answers, inputs, ownership, human control, approval,
explicit folder-delivery authorization, reconciliation, and migration. It never creates
missing project state. Project status is rechecked on each request. Read requests use
separate read-only connections; writes use existing-state connections. UI clients
should honor available actions, then handle conflicts from the authoritative Store.
Reposting an already authorized delivery reconciles an unresolved send or returns its
confirmed row; it does not resend or create another authorization.

### Project locks and lifecycle

Studio holds `state/studio.lock` with a nonblocking exclusive POSIX flock for each
project. Another studio can read a busy project but every write returns 409 busy.
The lock implementation is isolated for a future Windows port; Windows studio is not
claimed supported yet. Ready projects owned at startup reconcile unresolved folder
sends once and report results to stderr. Missing databases are never initialized.

`--handshake --port 0` prints exactly one flushed JSON line with `port` and `token`.
Closing stdin or sending SIGTERM stops the service, including active SSE and slow
clients; operational messages go to stderr. The default mode prints the local URL.
`GET /api/events` accepts a token header, or a token query parameter only on this route.
It sends retry/hello immediately, checks data_version, file identity/existence, and
project state every 0.5 seconds, and sends change events plus 15-second ping comments.
File replacement reopens the polling connection; no read transaction hides new commits.

### Decision desk

Open the printed URL. The page moves the token from the fragment into this tab's session
storage and removes it from the address; reloading the tab keeps working, a new tab
needs the printed URL again. A rejected token locks the page until it is reopened.

![Decision desk: authorizing a delivery](../images/studio/authorize-light.webp)

The left column shows **Needs you** (attention items across all projects) above the task
list; **New task** creates a task with a folder destination. Selecting an item opens its
task with action cards in place of the next-step banner: authorize delivery (the dialog
shows file, revision, checksum, destination, and a preview), answer a question (options
prefill the answer), approve or request changes on your own task, retry a blocked send,
check or confirm an unconfirmed send was not sent, log or dismiss feedback, supply input,
and resume. The `···` menu holds feedback, pause or resume, take over or hand back, and
cancel. Buttons appear only when `allowed` lists them; a conflict refreshes the task.
With several roots, the project switcher shows each project's pending count and state;
a project that needs migration shows an upgrade button (backup first), and a busy
project is read-only. Live updates come from `/api/events`; there is no polling.

The same page served by `serve` stays read-only: no token, inbox, actions, or settings.

The token-free read-only viewer also serves `/api/projects`, project-scoped task and
artifact reads, and `/api/events`. It has no attention endpoint, writes, or `allowed`
field. Its original routes, meta fields, and error shapes remain unchanged.
