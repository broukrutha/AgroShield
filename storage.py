"""Small, safe helpers for the JSON ledgers (atomic writes, one process-wide lock)."""
import json
import logging
import os
import tempfile
import threading
from pathlib import Path

log = logging.getLogger(__name__)

# Re-entrant: callers may hold it across a read-modify-write of a ledger.
json_lock = threading.RLock()


def ensure_dirs(*dirs):
    for d in dirs:
        os.makedirs(d, exist_ok=True)


def read_json(path, default=None):
    """Read JSON from *path*; return *default* if the file is missing, empty or corrupt."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read().strip()
    except FileNotFoundError:
        return default
    if not text:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        log.error("Corrupt JSON ledger ignored: %s", os.path.basename(str(path)))
        return default


def write_json_atomic(path, data):
    """Write JSON via a temp file + os.replace so a crash never leaves a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=4, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
