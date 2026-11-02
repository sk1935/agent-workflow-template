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
