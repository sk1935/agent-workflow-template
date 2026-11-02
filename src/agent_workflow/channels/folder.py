"""No-clobber, hard-link publication with separate receiver reconciliation."""

import hashlib
import os
from pathlib import Path
import stat

from ..errors import Conflict
from . import channel_for, project_lock


def candidates(store, delivery_id):
    facts = store.delivery_context(delivery_id)
    approval, artifact = facts["approval"], facts["artifact"]
    if channel_for(approval["destination"]) is None:
        raise Conflict("No folder channel for this destination.")
    directory = Path(approval["destination"][len("folder:"):])
    filename = Path(artifact["path"]).name
    primary = directory / filename
    alt = directory / f"{primary.stem}-v{approval['revision']}{primary.suffix}"
    temporary = directory / f".{filename}.{delivery_id}.tmp"
    return facts, primary, alt, temporary


def _sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def candidate_observations(primary, alt):
    """Record receiver facts for a human's not-sent confirmation; never infer it."""
    result = {}
    for name, path in (("primary", primary), ("alt", alt)):
        try:
            info = path.stat()
            result[name] = _sha(path) if stat.S_ISREG(info.st_mode) else "present:not-file"
        except FileNotFoundError:
            result[name] = "present:broken-link" if os.path.lexists(path) else "absent"
        except OSError as exc:
            raise Conflict("Cannot inspect candidate content; check the receiver before confirming not sent.") from exc
    return result


def _choose(primary, alt, digest):
    for path in (primary, alt):
        if not os.path.lexists(path):
            return path, False
        if path.is_file() and _sha(path) == digest:
            return path, True
    return None, False


def _fsync_directory(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _row(store, delivery_id):
    return store.delivery_context(delivery_id)["delivery"]


def _uncertain(store, delivery_id, path, *, found=False):
    if _row(store, delivery_id)["status"] == "sending":
        store.record_send_result(delivery_id, outcome="uncertain",
                                 evidence_id=f"folder:{'found' if found else 'written'}:{path}")


def _receipt(store, delivery_id, facts, path):
    if _sha(path) == facts["artifact"]["sha256"]:
        return store.record_receipt(delivery_id, sha256=facts["artifact"]["sha256"],
                                     destination=facts["approval"]["destination"],
                                     evidence_id=f"folder:sha256:{path}")
    return _row(store, delivery_id)


def deliver(store, delivery_id) -> dict:
    with project_lock(store.root):
        facts, primary, alt, temporary = candidates(store, delivery_id)
        # Deliberately outside the error handler: altered recorded output is a Conflict,
        # not evidence of a send attempt. begin_send must leave queued/not_sent intact.
        store.begin_send(delivery_id)
        published, owned_temp, found, target = False, False, False, None
        try:
            data = (store.root / facts["artifact"]["path"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != facts["artifact"]["sha256"]:
                store.record_send_result(delivery_id, outcome="not_sent", evidence_id="folder:artifact-changed")
                return _row(store, delivery_id)
            if not primary.parent.is_dir():
                store.record_send_result(delivery_id, outcome="not_sent", evidence_id="folder:missing-directory")
                return _row(store, delivery_id)
            for attempt in range(2):
                target, found = _choose(primary, alt, facts["artifact"]["sha256"])
                if target is None:
                    if owned_temp:
                        temporary.unlink()
                        owned_temp = False
                    store.record_send_result(delivery_id, outcome="not_sent", evidence_id="folder:target-exists")
                    return _row(store, delivery_id)
                if found:
                    # Existing matching bytes are also a possible completed send.
                    published = True
                    break
                if not owned_temp:
                    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    owned_temp = True
                    with os.fdopen(descriptor, "wb") as output:
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                try:
                    os.link(temporary, target)
                except FileExistsError:
                    if attempt == 0:
                        continue
                    raise
                published = True
                break
            if owned_temp:
                temporary.unlink()
                owned_temp = False
            if not found:
                _fsync_directory(primary.parent)
            _uncertain(store, delivery_id, target, found=found)
            # Reopen after publication/uncertain persistence; do not reuse copied bytes.
            return _receipt(store, delivery_id, facts, target)
        except Exception as exc:
            # This exact temporary name belongs to this delivery, including a remnant
            # that caused exclusive creation to fail. Never touch a candidate target.
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            if published:
                # Never claim not_sent after publication, even if persistence failed.
                try:
                    _uncertain(store, delivery_id, target, found=found)
                except Exception:
                    pass
            else:
                store.record_send_result(delivery_id, outcome="not_sent",
                                         evidence_id="folder:error:" + type(exc).__name__)
            return _row(store, delivery_id)


def reconcile(store, delivery_id) -> dict:
    with project_lock(store.root):
        facts, primary, alt, temporary = candidates(store, delivery_id)
        if facts["delivery"]["status"] not in ("sending", "uncertain"):
            raise Conflict("Only an unresolved send can be reconciled.")
        try:
            for target in (primary, alt):
                try:
                    if not target.is_file() or _sha(target) != facts["artifact"]["sha256"]:
                        continue
                    _uncertain(store, delivery_id, target, found=True)
                    return _receipt(store, delivery_id, facts, target)
                except OSError:
                    continue
            return _row(store, delivery_id)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


class FolderChannel:
    deliver = staticmethod(deliver)
    reconcile = staticmethod(reconcile)
