"""内存 TTL 缓存：线程安全，仅用于本阶段。

当前只做进程内缓存，不涉及磁盘 I/O；磁盘/文件缓存留待后续 cache/ 目录阶段。
"""

import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")


class CacheManager:
    """以字符串为键的进程内 TTL 缓存，用一把简单锁保证线程安全。"""

    def __init__(self) -> None:
        # key -> (过期时间, 值)；时间统一用 monotonic，避免系统时钟跳变影响 TTL。
        self._store: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str, default: Any = None) -> Any:
        """读取缓存；不存在或已过期时返回 default 并清理过期项。"""
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return default
            expires_at, value = entry
            if expires_at <= time.monotonic():
                del self._store[key]
                return default
            return value

    def set(self, key: str, value: Any, ttl: float) -> None:
        """写入缓存，ttl 为存活秒数。"""
        with self._lock:
            self._store[key] = (time.monotonic() + ttl, value)

    def invalidate(self, key: str) -> None:
        """删除指定键（不存在则忽略）。"""
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        """清空全部缓存。"""
        with self._lock:
            self._store.clear()

    def get_or_fetch(self, key: str, fetcher: Callable[[], T], ttl: float) -> T:
        """命中缓存则直接返回，否则调用 fetcher、写入缓存并返回其结果。

        fetcher 在锁外执行，避免慢速 I/O 长时间占用锁。
        """
        with self._lock:
            entry = self._store.get(key)
            if entry is not None:
                expires_at, value = entry
                if expires_at > time.monotonic():
                    return value
                del self._store[key]

        value = fetcher()
        self.set(key, value, ttl)
        return value
