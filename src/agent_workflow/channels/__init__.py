"""Local channel dispatch. External authenticated channels remain adapter work."""

from pathlib import Path
import threading

_locks = {}
_guard = threading.Lock()


def project_lock(root):
    """Serialize sends/reconciliation within this process, including separate Stores."""
    with _guard:
        return _locks.setdefault(str(Path(root).resolve()), threading.RLock())


def channel_for(destination):
    if isinstance(destination, str) and destination.startswith("folder:"):
        path = destination[len("folder:"):]
        if path and "\x00" not in path and Path(path).is_absolute():
            from .folder import FolderChannel
            return FolderChannel()
    return None
