"""使用单调时钟和按键合并加载的进程内缓存。"""

from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future
from threading import Lock
from time import monotonic
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class TTLCache(Generic[K, V]):
    def __init__(self, ttl: float = 600, max_entries: int = 256) -> None:
        self._ttl = ttl
        self._max_entries = max_entries
        self._entries: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._pending: dict[K, Future[V]] = {}
        self._lock = Lock()

    def _get(self, key: K) -> tuple[float, V] | None:
        entry = self._entries.get(key)
        if entry is not None and entry[0] <= monotonic():
            del self._entries[key]
            return None
        if entry is not None:
            self._entries.move_to_end(key)
        return entry

    def get(self, key: K) -> V | None:
        with self._lock:
            entry = self._get(key)
            return entry[1] if entry is not None else None

    def _set(self, key: K, value: V) -> None:
        self._entries[key] = (monotonic() + self._ttl, value)
        self._entries.move_to_end(key)
        if len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def set(self, key: K, value: V) -> None:
        with self._lock:
            self._pending.pop(key, None)
            self._set(key, value)

    def get_or_set(self, key: K, factory: Callable[[], V]) -> V:
        with self._lock:
            entry = self._get(key)
            if entry is not None:
                return entry[1]
            pending = self._pending.get(key)
            if pending is None:
                pending = self._pending[key] = Future()
                load = True
            else:
                load = False
        if not load:
            return pending.result()

        try:
            value = factory()
        except BaseException as exc:
            with self._lock:
                if self._pending.get(key) is pending:
                    del self._pending[key]
            pending.set_exception(exc)
            raise
        with self._lock:
            if self._pending.get(key) is pending:
                self._set(key, value)
                del self._pending[key]
        pending.set_result(value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._pending.clear()
