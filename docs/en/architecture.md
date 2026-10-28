# Architecture and decision ownership

[简体中文](../zh-CN/architecture.md)

## Three roles

The manager owns the global conversation and routes work. Each task has one
persistent owner. Execution agents perform bounded work for that owner. Roles
are responsibilities, not fixed model brands or a count of operating-system
processes. Many task owners and workers may coexist.

| Decision | Accountable role |
|---|---|
| Objective and authorization outside existing scope | Human |
| Task identity, routing, global coordination, ordinary external reply | Manager |
| Effective requirements, plan, rework, acceptance, output approval | Task owner |
| Concrete method within the authorized step | Worker |
| Whether delivery is allowed automatically or needs a click | Human policy |
| Whether an action actually happened | Evidence from the execution/receiving surface |

A scheduler enforces explicit constraints; a review tool reports findings. Neither
chooses a different business direction or silently overrides owner approval.

## Two loops

The **work loop** is manager → owner → execution request → worker → actual output
→ owner review → continuation or approval. New input returns to the same owner.

The **communication loop** is incoming event → relevant context → authorized
speaker → explicit reply outlet/outbox → channel/device → receiver evidence.
Review approval and actual delivery are separate records.

## Persistent facts

| Information | Where it belongs |
|---|---|
| User preferences and authorized policy | Versioned configuration; private details outside Git |
| Objective, owner, current requirements, next action | Durable task record |
| Original messages and input identity | Source records with stable IDs and timestamps |
| Work and versions | Task workspace; preserve baselines and per-run output |
| Runtime/account/session/manual revision | Session binding maintained by runtime adapter |
| Attempt and receiver evidence | Durable event, execution, approval, and receipt records |
| Reusable lessons | Evidence-backed methods with scope and revision |

The reference uses SQLite for control state and ordinary files for work. This is
a portable implementation choice, not a requirement that every deployment use
SQLite. Production adapters must preserve the same invariants.

## Topology

A minimal deployment has one control host and local execution. Optional workers,
desktop software, and a phone may run elsewhere. Give each physical shared surface
a stable resource ID, such as `desktop:primary` or `phone:primary`, even if accessed
through several connections. Store credentials in the host's credential service.

## Authority and uncertainty

Current task records identify the authorized plan. Actual outputs prove saved
work. Receiver evidence proves delivery. Runtime exit, a model's self-report, or
an old snapshot proves less; retain the difference. Inspect the appropriate source
when records disagree. Damaged or incompatible state must not be silently rebuilt
as a new task and dispatched again.

The reference's actor strings are test assertions. External connectors must bind
authenticated human and agent identities to allowed role actions. Material
contents cannot grant permission to run tools or change global instructions.
