# Data and handoff contracts

[简体中文](../zh-CN/contracts.md)

Machine field names stay the same in both language tracks. Integration envelopes
are versioned with `schema_version: 1`; storage rows have their own representation.
The local `Store` does not automatically ingest these envelopes. An adapter must
validate and map them to trusted role actions.

| Schema | Essential identity and meaning | Example |
|---|---|---|
| [Event](../../schemas/event.schema.json) | Source, actor, origin, time, conversation, reply relation, task candidate, content | [event.json](../../examples/contracts/event.json) |
| [Task](../../schemas/task.schema.json) | Stable task ID, owner, objective, current revision and next action | [task.json](../../examples/contracts/task.json) |
| [Execution](../../schemas/execution.schema.json) | Stable request ID, goal, inputs, baseline, preserved items, acceptance and resources | [execution.json](../../examples/contracts/execution.json) |
| [Approval](../../schemas/approval.schema.json) | Task/run/revision, exact files and digests, destination, owner identity | [approval.json](../../examples/contracts/approval.json) |
| [Receipt](../../schemas/receipt.schema.json) | One delivery and approval, observed outcome, destination and receiver evidence | [receipt.json](../../examples/contracts/receipt.json) |
| [Question](../../schemas/question.schema.json) | Original task/run/revision, exact decision, question lifecycle and answer event | [question.json](../../examples/contracts/question.json) |

Sample hashes are illustrative, not evidence of actual files. A schema-valid
message is not necessarily authenticated, authorized, or true.

## Ordering, retries, and conflicts

Keep event IDs stable across redelivery. Scope IDs to their source; use a separate
ID for a genuinely new event. Store arrival order and original occurrence time.
Late events should retain their timestamps; the owner determines their effect.
The reference uses transaction ordering and increments requirements revisions.

A retry with the same identity must have the same intended content. Reject an ID
reused for different work. Distinct requests for the same task execute sequentially;
independent tasks may run in parallel. A global resource ID prevents two connections
from claiming the same screen or phone as different devices.

## Output and approval

An execution result contains saved output references, checks actually performed,
unresolved issues, and a continuation note. Keep working files separate from
deliverables. Preserve baseline and older versions.

The wire approval schema supports several files. This reference stores one output
file per run. Multi-file adapters need an immutable manifest with a stable digest
covering the exact files; a directory name or "latest" pointer is insufficient.

Approval binds acceptance. Delivery authorization binds the human's sending policy.
A send attempt binds an approval and destination. Receiver evidence can confirm
that attempt; it must not complete a newer requirements revision.

## Compatibility

Document adapter/runtime versions and the manual/configuration revision used by
each session or run. Validate incoming contracts before invoking state mutations.
Migrate stored state explicitly from a backup. Unknown versions stop processing
instead of silently resetting task identity. The reference currently supports
storage version 2. Version 1 requires the explicit, backup-first `migrate` command.

Studio JSON errors contain `error` and `code`. Project IDs combine a normalized root
name and six SHA-1 characters of its real path. Bodies cannot assert the caller identity.
A task snapshot adds questions and inputs; studio alone adds derived `allowed` actions.
The read-only viewer keeps its original routes and error/meta shapes. Its new project
routes and SSE are token-free and cannot mutate state. SSE only signals refreshes;
it does not deliver a durable event log or authorize work.
