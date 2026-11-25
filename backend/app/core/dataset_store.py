"""In-memory store for parsed uploads (MANIFESTO §7).

The URL carries an opaque ``dataset_id``; the parsed report lives here, never on disk.
Each access extends the entry's life by the TTL (a rolling window). Each client may hold a few
datasets; its newest upload replaces its own oldest one, so no client can push out another's.
The overall cap still bounds memory; when it is reached, the least recently used entry goes.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from app.transformers.normalizer import NormalizedReport


@dataclass(frozen=True)
class StoredDataset:
    report: NormalizedReport
    expires_at: float  # epoch seconds
    owner: str


class DatasetStore:
    def __init__(
        self,
        ttl_seconds: float,
        max_entries: int,
        max_per_owner: int | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._max_per_owner = max_per_owner or max_entries
        self._clock = clock
        self._entries: OrderedDict[UUID, StoredDataset] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, dataset_id: UUID, report: NormalizedReport, owner: str = "") -> StoredDataset:
        now = self._clock()
        with self._lock:
            self._purge_expired(now)
            own = [key for key, entry in self._entries.items() if entry.owner == owner]  # oldest first
            for key in own[: max(0, len(own) - self._max_per_owner + 1)]:
                del self._entries[key]
            while len(self._entries) >= self._max_entries:
                self._entries.popitem(last=False)
            entry = StoredDataset(report=report, expires_at=now + self._ttl, owner=owner)
            self._entries[dataset_id] = entry
            return entry

    def get(self, dataset_id: UUID) -> StoredDataset | None:
        now = self._clock()
        with self._lock:
            self._purge_expired(now)
            entry = self._entries.get(dataset_id)
            if entry is None:
                return None
            refreshed = StoredDataset(report=entry.report, expires_at=now + self._ttl, owner=entry.owner)
            self._entries[dataset_id] = refreshed
            self._entries.move_to_end(dataset_id)
            return refreshed

    def __len__(self) -> int:
        with self._lock:
            self._purge_expired(self._clock())
            return len(self._entries)

    def _purge_expired(self, now: float) -> None:
        expired = [key for key, entry in self._entries.items() if entry.expires_at <= now]
        for key in expired:
            del self._entries[key]
