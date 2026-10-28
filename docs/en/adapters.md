# Integration adapters

[简体中文](../zh-CN/adapters.md)

The Python [interfaces](../../src/agent_workflow/adapters.py) are contracts only.
There are no bundled authenticated model, channel, or phone implementations.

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
