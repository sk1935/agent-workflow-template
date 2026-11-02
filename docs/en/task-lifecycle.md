# Task lifecycle and control

[简体中文](../zh-CN/task-lifecycle.md)

## Normal work

1. Receive an authenticated event with stable source identity, time, conversation,
   reply relation, and input references. Deduplicate before creating work.
2. The manager resolves the task and assigns one owner. Ambiguous short replies
   retain their original question; task association is never guessed from proximity alone.
3. The owner records requirements with sources and a delivery plan. Check required
   inputs. Wait only on dependencies that matter; preserve independent progress.
4. Submit an execution request and return promptly. A durable runner claims work,
   obtains required resources, and binds execution to a requirements revision.
5. The worker saves actual output and a continuation note. Completion describes
   the run. The owner reads the files and decides acceptance or consolidated rework.
6. Approval binds task, run, requirements revision, output digest, and destination.
   Apply the human's delivery policy, send the approved content, then reconcile
   receiving evidence. Keep an unresolved attempt distinct from a failed attempt.
7. New feedback continues under the existing owner and preserves earlier versions.

```mermaid
stateDiagram-v2
    [*] --> ready
    ready --> running: claim queued run
    running --> review: save output
    review --> ready: revise requirements
    review --> running: claim rework
    review --> approved: owner approval
    approved --> delivered: matching receiver evidence
    delivered --> ready: new feedback
    ready --> waiting_input
    waiting_input --> ready: owner verifies input
    ready --> paused
    paused --> ready
    ready --> cancelled
```

The diagram shows the main task path. Runs, approvals, and sends have independent
statuses; they must not all be compressed into one task status.

## Changes and control

Requirements are active, locked, or replaced. Replacement is explicit and keeps
the old text and source. Unlock a protected item deliberately before replacing it.
A new requirement increments the revision, cancels queued stale work, and supersedes
old approval. Running work keeps its original snapshot; the owner sees new input
and decides whether to redirect, stop, or finish the bounded step. The local
reference records the new revision but does not send live guidance to a worker.

The reference supports wait/pause/cancel between runs. A live worker must first
stop through its execution adapter. Use `confirm_run_stopped` after a verified stop,
or `recover_expired` for an expired run with the same stop evidence. Neither
method kills remote work.
Cancellation preserves history and files. Resuming waiting_input requires the owner;
a human can resume a human-paused task using the restoration rules below.

## Wake-up and human interaction contract

| Trigger | Recipient and action |
|---|---|
| New external message | Manager associates the task and answers/routes |
| Input arrived | Original owner reads it and decides readiness |
| Run ended or became unresponsive | Owner receives files and actual execution facts |
| Human answered a question | Restore the originating task/question/version and wake its owner |
| Follow-up time reached | Manager checks for new replies before deciding to contact someone |
| Receiver evidence arrived | Reconcile that delivery identity; do not complete a newer revision |

Questions are persisted with task, optional run, requirements revision, options, and
open/resolved/superseded state. Only the owner asks or withdraws; only a human answers.
Answers may be free text and retain both question and current task revisions in history.
A requirements change does not close questions. Cancellation supersedes open questions.
Stable request keys deduplicate asking; an identical answer by the same human is a retry.
These Store operations do not themselves provide a UI or wake-up scheduler.

## Time and budget

Use offset-bearing ISO timestamps and a configured display timezone. Distinguish
delivery deadline, latest useful input time, follow-up time, execution timeout,
and resource lease expiry. A date-only deadline needs an explicit local convention.
Priority and exclusive resources belong in scheduling; text or file work can run
in parallel when independent. Respect human-authorized run/spend/time limits.
The reference enforces submitted-run count only. Deadline, cost, reminder, and
priority policies require a scheduler adapter.

## Human inputs

A human submits input with a stable request key. It remains received until the owner
registers it as a requirement or dismisses it with a reason. Registration shares the
normal requirement rules, including replacement, locks, revision changes, and stale
work invalidation. Its source is the input identity. If the submitting human already
owns the task, the same transaction receives and registers the input. Earlier inputs
and source text remain in history. Cancelled tasks refuse new input and registration;
legal retries return their existing rows.

## Human ownership and control

A human can explicitly take over or hand back a task, including while a run is active.
The owner change records both identities and its reason; approval and task status stay
unchanged. Creation records the actor and original owner for this history.
Human pause preserves queued work, approval, and queued delivery. No running worker
may be paused or cancelled without a verified stop. Human pause/cancel also refuses
any sending/uncertain delivery; reconcile it or confirm it was not sent first. The
owner-only `set_control` keeps its existing behavior. Resume restores the pre-pause
state, degrading approved to review without current approval, then review to ready
without a current completed output. An owner pause without a saved prior state resumes
to ready. If the pre-pause state was waiting_input, its human owner resumes directly
to ready; another human restores waiting_input. A retry returns the same row without
an event when the latest task event is that same actor's pause-to-resume event and its
result still matches the task state. Resuming waiting_input directly requires ownership.
Cancellation invalidates queued runs, valid approvals, queued/not-sent deliveries, and
open questions. Delivered tasks cannot be paused or cancelled. A human can record
independent evidence that an unresolved send did not happen before retrying it.
