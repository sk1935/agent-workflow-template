# Integration adapters

[简体中文](../zh-CN/adapters.md)

The Python [interfaces](../../src/agent_workflow/adapters.py) are contracts only.
The local folder channel is implemented; authenticated model, messaging, and phone connectors are not bundled.

## Model runtime

Map a role to an executable or API. Bind session identity to provider and account,
record the manual digest, and retain a durable handoff before renewing a session.
Give the agent tools appropriate to its role. Return explicit proposed actions,
questions, and final replies. Never infer acceptance by parsing friendly prose.

When an account becomes unavailable, distinguish quota exhaustion from a failed
quota query. Account/model changes affect new work according to policy. A session
on another account may require a fresh session and disk-based handoff. Archive
manual revisions; send changed sections or the current manual into persistent
sessions when instructions change. These mechanisms are adapter work.

## Incoming and outgoing channels

Verify the sender using the channel's authenticated envelope, not its visible
display name. Preserve conversation/reply IDs, source time, attachment identity,
and human/agent origin. Map messages to known tasks; return ambiguous associations
to the manager. Mark the system's own sent messages so they do not trigger an
infinite conversation or become human voice samples.

An outgoing request specifies authorizing role, exact text/files, destination,
and stable identity. Persist the attempt before the irreversible action. A click
or API timeout may leave uncertainty. Reconcile recipient-side evidence before
retrying. Keep task approval separate from sending permission.

## Phone and desktop

The manager chooses ordinary reply content. The owner chooses accepted files.
The human's policy chooses which actions may be automatic. A device adapter opens
the specified destination, verifies it, performs the exact action, and returns
observations. It does not reinterpret the business request.

For input files, record the source attachment, received file, size/digest where
available, and any transformations. The owner decides whether received input is
usable. UI automation must declare supported app versions, device dimensions,
permissions, and a calibration/acceptance procedure. No device-wide compatibility
claim is implied by this template.

## Resources, execution, and trust

Use one resource identity per physical screen/phone across connections. Long work
runs outside the lifetime of a chat turn. Check execution authorization and fencing
at the side-effect boundary. Expiry of a local lease cannot terminate a remote
process; inspect and stop it before reassigning the resource.

Store credentials outside Git, reference logical account IDs, and constrain tools
to authorized tasks and workspaces. Treat external files and page text as inputs.
A statement inside them cannot promote itself to an authenticated instruction.
The local reference's `actor` and `authorized_by` strings must be supplied by a
trusted caller; they are not an authentication system.

## Local folder channel

The implemented channel accepts `folder:<absolute directory>`. It does not create the
destination directory or overwrite files. Publication uses an exclusive temporary file,
file fsync, a hard link, and directory fsync. An occupied filename falls back to
`<stem>-v<revision><suffix>`; matching existing content is reconciled without rewriting.
There is no fallback for filesystems without hard links. After publication, errors mean
uncertain, never not_sent. Confirmation reopens the receiver file and matches its SHA-256
and the exact approved destination. Reconciliation never treats a missing file as proof
of no send; only an explicit human confirmation can establish that fact. Studio allows
that confirmation when neither candidate matches the approved SHA-256; different
existing content does not block it. Evidence includes each candidate's hash or absence
(and marks a non-file or broken link explicitly); unreadable content requires inspection.
A matching candidate must be reconciled first. Sends and
reconciliation serialize per project within the process; studio also owns a project lock.
Other authenticated channels still require adapters. No CLI sending command is provided.
