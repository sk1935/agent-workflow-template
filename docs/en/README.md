# Documentation map

[简体中文](../zh-CN/README.md) · [Home](../../README.md)

| Guide | What it answers |
|---|---|
| [Architecture](architecture.md) | Roles, decision owners, topology, authority, and durable memory |
| [Task lifecycle](task-lifecycle.md) | Intake, revision, waiting, execution, control, review, delivery, and feedback |
| [Contracts](contracts.md) | Event/task/run/approval/receipt envelopes and compatibility |
| [Communication](communication.md) | Plain language, audience, reply outlets, voice samples, and review criteria |
| [Adapters](adapters.md) | Runtime, channel, phone, trust, and shared-resource integration |
| [Deployment](deployment.md) | What runs locally and how to add external components |
| [Operations](operations.md) | Inspection, recovery, evidence, budgets, backups, and upgrades |
| [Desktop app](desktop.md) | Installing Agent Studio, projects, notifications, files, and building the dmg |
| [Customization](customization.md) | How to adopt the template without importing another business's rules |
| [Testing](testing.md) | Local checks, scenario coverage, and external integration acceptance |
| [Design lessons](design-lessons.md) | Why ownership, evidence, and context matter |

## Implementation coverage

| Capability | This release |
|---|---|
| Transactional local task state and ordered history | Implemented in `Store` |
| Local read-only viewer | Implemented: JSON API and a static page with an animated role stage and event replay |
| Local studio human decisions | Implemented: Store, authenticated API, the decision desk page, and the macOS app ([Desktop app](desktop.md)) |
| Owner-only decisions, request deduplication, requirements revision | Implemented; caller identity is trusted by the reference |
| Preserved run outputs, digest checks, explicit approval and delivery authorization | Implemented; one output file per run in this small reference |
| Local execution leases, stale-token rejection, exclusive resource reservation | Implemented; expiry alone never releases a resource |
| Reopen persisted work, interrupted-run recovery, pause/wait/cancel between runs | Implemented |
| Local folder delivery, uncertain send, matching receiver evidence, old-receipt isolation | Implemented; hard-link publication without overwriting existing files |
| Human-like communication rules and paired examples | Bilingual manuals and human-review fixtures |
| Autonomous manager/owner/worker model calls | Interface and manuals; adapter required |
| Channel authentication, reply correlation, reply outlet | Architecture contract; adapter required |
| Questions, answers, and human inputs | Implemented in Store and studio API; UI and reminder scheduler still require adapters |
| Phone UI, file receiving, remote desktop, remote worker termination | Architecture contract; adapter required |
| Provider quota checks, account failover, spend/deadline enforcement | Architecture contract; adapter required; local run-count limit implemented |
| Model session renewal, manual-diff injection, cost telemetry | Architecture contract; adapter required |

The reference is deliberately inspectable. It demonstrates invariants without
claiming to be a fully connected autonomous service. Both documentation tracks
describe the same scope; identifiers and JSON property names are language-neutral.
