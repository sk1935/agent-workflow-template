# Three-Layer Agent Workflow

[English](README.md) · [简体中文](README.zh-CN.md)

A domain-neutral architecture template for **one manager, one owner per task,
and execution agents**. It explains how long-running work survives conversation
boundaries, how people stay in control, and how an agent communicates clearly.

The repository contains bilingual role manuals, architecture and operating guides,
configuration examples, data contracts, behavioral tests, and a runnable local
reference. **The local demo uses deterministic role stand-ins. It makes no model,
messaging, or device calls. Real integrations require adapters.**

## Architecture

```mermaid
flowchart TB
    H[Human] <--> M[Manager]
    I[Message / file / scheduled event] --> M
    M <--> O1[Task owner A]
    M <--> O2[Task owner B]
    O1 <--> W1[Execution agent]
    O2 <--> W2[Execution agent]
    S[(Durable state and versioned files)]
    M <--> S
    O1 <--> S
    O2 <--> S
    W1 <--> S
    W2 <--> S
    M --> C[Channel / phone tools]
    O1 -->|Approved version| C
    O2 -->|Approved version| C
    C --> R[Receiver evidence]
    R --> S
```

Each decision has one owner. Background runners transport requests, acquire
resources, collect evidence, and wake the appropriate role. They do not become
additional decision-making agents. A tool's review findings inform the task
owner; approval remains an explicit owner action.

## Try the local reference

Stop old writers before migrating v1 state; `migrate` holds the write lock while
a separate read-only connection creates and verifies a backup. Studio serves the
decision desk in the browser at the printed URL. The same desk is also a macOS app
with system notifications; see [Desktop app](docs/en/desktop.md).

Python 3.11 or newer is required. From this repository, without installing anything:

```bash
PYTHONPATH=src python3 -m agent_workflow demo --root . --language en
PYTHONPATH=src python3 -m agent_workflow show TASK-DEMO --root .
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 scripts/check_docs.py
PYTHONPATH=src python3 -m agent_workflow serve --root .
PYTHONPATH=src python3 -m agent_workflow studio --root . --me human:local
PYTHONPATH=src python3 -m agent_workflow migrate --root .
```

On PowerShell, set `$env:PYTHONPATH = 'src'` and use `python` in place of `python3`.
Alternatively install with `python3 -m pip install -e .`; then use `agent-workflow`.

The fictional product-comparison task creates a first version, receives feedback,
reopens persisted state, saves a revision, records owner approval and human
authorization, simulates sending, and independently checks a local receiver file.
An output directory and SQLite database are created under `workspace/` and
`state/`; both are ignored by Git. Use another `--root` for a fresh demonstration.

## Read in this order

1. [Documentation map and implementation coverage](docs/en/README.md)
2. [Architecture and decision ownership](docs/en/architecture.md)
3. [Task lifecycle and control](docs/en/task-lifecycle.md)
4. [Role manuals](agents/en/manager.md) and [shared communication rules](agents/en/communication.md)
5. [Communication: speaking plainly](docs/en/communication.md)
6. [Contracts](docs/en/contracts.md), [adapters](docs/en/adapters.md), and [deployment](docs/en/deployment.md)
7. [Operations](docs/en/operations.md), [customization](docs/en/customization.md), and [testing](docs/en/testing.md)

## Repository map

| Path | Purpose |
|---|---|
| `agents/en/`, `agents/zh-CN/` | Matching role manuals; load one language per session |
| `docs/en/`, `docs/zh-CN/` | Matching architecture and operating guides |
| `config/` | Integration and voice design examples; not loaded by the local CLI |
| `src/agent_workflow/` | Small local state/execution/delivery reference, adapter interfaces, and the viewer/studio page (`web/`) |
| `desktop/` | Agent Studio macOS app: Tauri shell around the bundled engine |
| `schemas/` | Versioned integration contracts |
| `examples/` | Fictional communication and contract examples |
| `methods/` | Task review and evidence-based retrospective methods |
| `tests/`, `.github/workflows/` | Behavioral tests, document checks, and CI |

## Scope

The reference targets a single operator coordinating multiple tasks on one host.
SQLite transactions protect concurrent local updates. Shared device resources are
reserved explicitly; an expired lease requires evidence that the old worker has
stopped before release. Token fencing in this store does not stop an external
process or make remote side effects safe by itself.

Actual model calls, incoming channel authentication, automatic routing, autonomous
scheduling, phone UI operations, account failover, and cross-host deployment are
documented integration work, not preinstalled features. See the [coverage table](docs/en/README.md).
No original production configuration or operational history is included.

[MIT license](LICENSE) · [Contribution guide](CONTRIBUTING.md) · [Provenance](NOTICE.md)
