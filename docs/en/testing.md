# Verification

[简体中文](../zh-CN/testing.md)

Run the standard-library tests and document checks from the repository root:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 scripts/check_docs.py
```

Install `.[dev]` to include JSON Schema validation. CI installs those extras and
tests on Ubuntu with Python 3.11 and 3.13. Tests use temporary roots, fictional
content, and local files; no real channel or account is contacted.

- Explicit v1 to v2 migration holds the write lock through verified backup and upgrade; concurrent writers wait, failures roll back, and old/unknown state is not silently reset.

## Behavior covered locally

- Duplicate intake and execution identities do not create duplicate work.
- Two concurrent claimers cannot both own one run.
- Only the assigned task owner can change requirements or approve output.
- Locked requirements need explicit unlocking before replacement.
- New requirements cancel queued stale work and invalidate approval.
- Running work preserves its snapshot; stale output cannot receive current approval.
- Mutated output is rejected before delivery.
- Sending/uncertain survives restart and cannot be blindly retried.
- Destination and content must match receiver evidence.
- A late receipt cannot complete a newer requirements revision.
- Expired execution needs stop evidence before releasing a shared resource.
- Old or expired tokens cannot continue writing through the store.
- Pause, cancellation constraints, submitted-run limits, and state-version checks hold.
- Both demo languages finish with two preserved versions and confirmed local delivery.
- Contract examples match schemas; confirmed receipts require a digest.
- Documentation links, bilingual file parity, and TOML syntax are checked.

## External integration acceptance

For each actual connector, record the tested provider/account context, app/device
version, operating system, and capability. Exercise incoming sender verification,
reply association, own-message recognition, attachment identity, real interruption,
human answer correlation, exact-destination sending, uncertainty reconciliation,
and shared-device exclusion. Stop old workers before resource reassignment.
Passing local tests does not certify an external adapter.

## Communication evaluation

Use the fictional [cases](../../examples/communication/cases.json) for human review.
Assess relevance, accuracy, uncertainty, actionable detail, audience fit, and
unnecessary repetition. The fixtures describe expected behavior; they are not a
regex-based natural-language quality score. Include longer explanations when the
recipient needs them and silence when no new message is useful.

## Studio verification

The standard-library suite also covers:

- Version 2 creation and existing-only opening; v1 rejection without mutation; backup
  integrity, versions and table counts; rollback, concurrent migration, and waiting writers.
- Question and input authorization, legal retries, cancellation, owner changes, and
  pause restoration/degradation without dropping queued work or approval.
- Folder publication collisions, changed source content, pre/post-publication failures,
  unresolved recovery, exact receipt matching, and per-project send serialization.
- Every attention kind, stable keys, current-version filtering, waiting-input suppression,
  owner actions, and empty actions for busy projects.
- Tokens including non-ASCII values, Host/Origin checks, JSON/body limits, bound actor
  identity, write routes, no-channel rejection without authorization, and delivery retries.
- SSE updates after commits/deletion/replacement, ping comments, independent project
  locks across processes, startup reconciliation, and handshake shutdown with live SSE
  and a slow client in under two seconds. Viewer routes remain read-only.

Create fictional Chinese fixtures in a fresh root, then open the same identity:

```bash
PYTHONPATH=src python3 desktop/scripts/seed-demo.py ./studio-demo --me human:local
PYTHONPATH=src python3 -m agent_workflow studio --root ./studio-demo --me human:local
```

The seed uses public Store actions and refuses an existing database. It includes all
eight attention kinds, a confirmed delivery, a running task, and human-owned tasks.
Open the printed URL to exercise the decision desk; the notification scheduler still needs integration. For an end-to-end
upgrade check, create v1 with the baseline demo, assert the new show command refuses it,
migrate, inspect both database versions and the backup, then repeat migration as a no-op.
For studio acceptance, check token/Origin rejection, answer removal, exact outbox SHA-256,
confirmed task state, repeated authorization without another file, and stdin-EOF exit.
Keep per-run proof scripts and virtual environments outside the repository.

The M1 acceptance regressions send raw malformed request targets over sockets to both
servers and verify rejection without state changes. They also cover unresolved-send
control guards, cancelled-task reconciliation attention, candidate-hash evidence,
actor-bound resume retries, retry eligibility, and locked initialization of empty v0
files. Repeated-delivery tests patch `FolderChannel.deliver` itself and assert no call.
