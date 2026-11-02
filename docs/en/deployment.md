# Deployment

[简体中文](../zh-CN/deployment.md)

## Local reference

Use Python 3.11+. The runtime uses only the standard library. On macOS/Linux,
from the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/agent-workflow demo --root . --language en
.venv/bin/agent-workflow show TASK-DEMO --root .
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/check_docs.py
```

On Windows, use `.venv\Scripts\python.exe` and `.venv\Scripts\agent-workflow.exe`.
For the no-install path and PowerShell environment syntax, see the
[README](../../README.md). Development extras add schema validation; normal runtime
requires no downloaded package beyond the build/install tooling.

## Runtime files

| Path under `--root` | Contents |
|---|---|
| `state/workflow.sqlite3` | Tasks, requirements, runs, approvals, deliveries, questions, inputs, ordered events |
| `state/backups/` | Verified pre-migration state backups |
| `state/studio.lock` | Studio project ownership lock |
| `workspace/<task>/outputs/<run>/` | Preserved output for that run |
| `workspace/<task>/receiver/` | Local demo's received file |

These are private runtime files ignored by Git. Closing and reopening a `Store`
keeps task identity and facts. The CLI provides a local demonstration, inspector, and explicit migration.
Studio adds a local human-decision API, not an autonomous runner or scheduler.

## Connect a real system incrementally

1. Load the common agreement, one role manual, and communication manual in one
   language. Bind the runtime to a logical provider/account/session identity.
2. Implement a trusted local runtime adapter and persistent execution runner.
3. Add one incoming/outgoing channel, authentication, correlation, and a durable
   final-reply outbox. Test read-only receipt reconciliation before live sending.
4. Add shared phone/desktop resources only where the workflow needs them. Complete
   device calibration and exact-destination acceptance tests.
5. Add wake-up scheduling for new messages, execution results, input arrivals,
   human answers, and follow-ups, using the existing manager and owners.

`config/*.example.toml` documents intended integration configuration. It is not an
active service configuration; no component reads it automatically. Replace sample
values with logical references and implement validated loading in your adapter.
Copy `.env.example` only when an integration actually needs credentials.

## Support boundary

The local reference is standard-library Python. CI checks Python 3.11 and 3.13 on
Ubuntu. Host-specific services, messaging applications, mobile automation, network
filesystems, and external runtimes require their own tested deployment instructions.
No production daemon is installed by these commands.

## Local decision service

`agent-workflow studio` runs a local HTTP decision service, not an autonomous runner.
It uses only the Python standard library. Keep its host bound to loopback and protect
the per-launch token. No external model, mail, or messaging connector is installed.

Studio uses POSIX flock and is supported here on macOS/Linux. The core demo and
viewer remain separate from the future Windows studio lock implementation.
