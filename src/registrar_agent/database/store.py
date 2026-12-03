"""JSON file storage: the only code that reads and writes files under data/.

Layout: one JSON file per record at data/<collection>/<key>.json, and
add-only JSON Lines logs at data/<name>.jsonl. Writes go to a temporary file
that is renamed over the target, so a crash never leaves a half-written file,
and a per-collection file lock stops two writers from interleaving.
"""

import json
import os
import re
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from filelock import FileLock

SCHEMA_VERSION = 1
KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")


def now() -> str:
    """Timestamps are stored as ISO 8601 text, because JSON has no date type."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def file_key(key: str) -> str:
    """Turn a record key such as 'CS 101' into a safe file name such as 'CS_101'."""
    safe = str(key).replace(" ", "_")
    if not KEY_PATTERN.match(safe) or ".." in safe:
        raise KeyError(f"Invalid record key {key!r}")
    return safe


class JsonStore:
    """Read and write JSON records and logs inside one data folder."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, tuple[threading.RLock, FileLock]] = {}
        self._locks_guard = threading.Lock()
        # Line counts of add-only logs, so appending does not re-read the whole log.
        # Keyed by log name: (line count, file size) — a size change means
        # another process appended, so the lines are counted again.
        self._log_counts: dict[str, tuple[int, int]] = {}

    @contextmanager
    def lock(self, name: str) -> Iterator[None]:
        """Hold the lock for a collection or log while reading and writing it.

        A thread lock guards against parallel agents in this process; the file
        lock guards against other processes.
        """
        with self._locks_guard:
            if name not in self._locks:
                self.root.mkdir(parents=True, exist_ok=True)
                self._locks[name] = (threading.RLock(),
                                     FileLock(str(self.root / f".{name}.lock")))
            thread_lock, file_lock = self._locks[name]
        with thread_lock, file_lock:
            yield

    def _path(self, collection: str, key: str) -> Path:
        return self.root / collection / f"{file_key(key)}.json"

    def get(self, collection: str, key: str) -> dict[str, Any] | None:
        try:
            path = self._path(collection, key)
        except KeyError:
            return None
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def all(self, collection: str) -> list[dict[str, Any]]:
        folder = self.root / collection
        if not folder.is_dir():
            return []
        return [json.loads(path.read_text(encoding="utf-8"))
                for path in sorted(folder.glob("*.json"))]

    def put(self, collection: str, key: str, value: dict[str, Any]) -> None:
        path = self._path(collection, key)
        record = {"schema_version": SCHEMA_VERSION, **value}
        with self.lock(collection):
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as file:
                    json.dump(record, file, indent=2, ensure_ascii=False)
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(temp, path)
            except BaseException:
                Path(temp).unlink(missing_ok=True)
                raise

    def delete(self, collection: str, key: str) -> bool:
        path = self._path(collection, key)
        with self.lock(collection):
            if not path.exists():
                return False
            path.unlink()
            return True

    def append(self, log: str, value: dict[str, Any]) -> int:
        """Add one line to a JSON Lines log and return its 1-based line number."""
        path = self.root / f"{log}.jsonl"
        with self.lock(log):
            size = path.stat().st_size if path.exists() else 0
            cached = self._log_counts.get(log)
            count = cached[0] if cached and cached[1] == size else self._count_lines(path)
            with path.open("a", encoding="utf-8") as file:
                file.write(json.dumps({"schema_version": SCHEMA_VERSION, **value},
                                      ensure_ascii=False) + "\n")
                file.flush()
                os.fsync(file.fileno())
            self._log_counts[log] = (count + 1, path.stat().st_size)
        return count + 1

    @staticmethod
    def _count_lines(path: Path) -> int:
        if not path.exists():
            return 0
        with path.open(encoding="utf-8") as file:
            return sum(1 for line in file if line.strip())

    def read_log(self, log: str) -> list[dict[str, Any]]:
        path = self.root / f"{log}.jsonl"
        if not path.exists():
            return []
        with path.open(encoding="utf-8") as file:
            return [json.loads(line) for line in file if line.strip()]
