# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistent log storage for the Asyncz dashboard /logs view.

Asyncz only ships an in-memory store (lost on restart). This backs the same
fast in-memory query with a durable JSONL file on a Docker volume: the file is
replayed into the buffer on startup and appended to on every record, so task
execution history survives worker restarts.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from asyncz.contrib.dashboard.logs.storage import LogEntry, MemoryLogStorage

# Rewrite the file from the (bounded) buffer once it grows past this, so the
# JSONL can't grow without bound.
_MAX_BYTES = 16 * 1024 * 1024


class FileLogStorage(MemoryLogStorage):
    def __init__(self, path: str | Path, maxlen: int = 10_000) -> None:
        super().__init__(maxlen=maxlen)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    def _serialize(self, e: LogEntry) -> str:
        return json.dumps(
            {
                "ts": e.ts.isoformat(),
                "level": e.level,
                "message": e.message,
                "logger": e.logger,
                "task_id": e.task_id,
                "extra": e.extra,
            },
            default=str,
        )

    def _load(self) -> None:
        if not self.path.exists():
            return
        lines = self.path.read_text(encoding="utf-8").splitlines()
        for raw in lines[-self.buffer.maxlen :]:
            try:
                d = json.loads(raw)
                d["ts"] = datetime.fromisoformat(d["ts"])
                self.buffer.append(LogEntry(**d))
            except Exception:
                continue

    def _rewrite_locked(self) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            "".join(self._serialize(e) + "\n" for e in self.buffer),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    def append(self, entry: LogEntry | dict[str, Any]) -> None:
        coerced = self._coerce_entry(entry)
        with self.mutex:
            self.buffer.append(coerced)
            try:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(self._serialize(coerced) + "\n")
                if self.path.stat().st_size > _MAX_BYTES:
                    self._rewrite_locked()
            except Exception:
                # Never let logging persistence break a job.
                pass
