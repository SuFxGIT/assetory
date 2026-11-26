"""A tiny TTL cache for fetched pages.

Toggling a filter back and forth is a normal way to browse, and it should not
re-hit ThePosterDB every time. Entries are small (HTML strings) and the cache
is bounded, so it stays well clear of container memory limits.
"""
import time
from collections import OrderedDict


class TTLCache:
    def __init__(self, ttl_seconds: int = 300, max_entries: int = 128) -> None:
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._store: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def get(self, key: str) -> str | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.monotonic() > expires_at:
            del self._store[key]
            return None
        self._store.move_to_end(key)
        return value

    def set(self, key: str, value: str) -> None:
        self._store[key] = (time.monotonic() + self.ttl, value)
        self._store.move_to_end(key)
        while len(self._store) > self.max_entries:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


class BytesCache:
    """Bounded LRU for binary blobs, budgeted by total bytes.

    Thumbnails are ~75 KB each and a grid page shows 24, so a modest budget
    keeps a good few pages of browsing resident without the container's
    memory wandering.
    """

    def __init__(self, max_bytes: int = 48 * 1024 * 1024) -> None:
        self.max_bytes = max_bytes
        self._store: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._bytes = 0

    def get(self, key: str) -> tuple[bytes, str] | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        self._store.move_to_end(key)
        return entry

    def set(self, key: str, data: bytes, content_type: str) -> None:
        if key in self._store:
            self._bytes -= len(self._store[key][0])
        self._store[key] = (data, content_type)
        self._store.move_to_end(key)
        self._bytes += len(data)
        while self._bytes > self.max_bytes and self._store:
            _, (evicted, _ct) = self._store.popitem(last=False)
            self._bytes -= len(evicted)

    @property
    def total_bytes(self) -> int:
        return self._bytes

    def __len__(self) -> int:
        return len(self._store)
