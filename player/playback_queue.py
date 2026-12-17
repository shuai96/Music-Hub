"""播放队列：纯 Python 实现，不依赖任何 GUI 框架。

负责播放顺序、随机播放与循环语义；只操作 :class:`PlaybackResource`，
不涉及任何音频播放或网络访问。
"""

from __future__ import annotations

import random
from enum import Enum
from typing import Iterable

from core.interfaces import PlaybackResource


class RepeatMode(str, Enum):
    """循环模式。"""

    OFF = "off"    # 顺序播放，队尾即停止
    ONE = "one"    # 单曲循环
    ALL = "all"    # 列表循环


class PlaybackQueue:
    """确定性的播放队列。

    ``_items`` 保存资源，``_index`` 指向当前资源在 ``_items`` 中的位置
    （-1 表示无当前项）。``_shuffle_order`` 是 ``_items`` 索引的一个排列，
    开启随机播放时 next/previous 依该排列推进；结束随机播放则按自然顺序。

    随机源可通过 ``rng`` 注入，便于测试时用固定种子复现洗牌结果。
    """

    def __init__(
        self,
        resources: Iterable[PlaybackResource] | None = None,
        shuffle: bool = False,
        rng: random.Random | None = None,
    ) -> None:
        self._items: list[PlaybackResource] = []
        self._index = -1
        self._shuffle = bool(shuffle)
        self._rng = rng if rng is not None else random.Random()
        self._shuffle_order: list[int] = []
        if resources:
            self.add(resources)

    # ------------------------------------------------------------------
    # 播放顺序辅助
    # ------------------------------------------------------------------
    def _rebuild_order(self) -> None:
        """重建索引排列；随机模式下洗牌，否则保持自然顺序。"""
        order = list(range(len(self._items)))
        if self._shuffle:
            self._rng.shuffle(order)
        self._shuffle_order = order

    def _order(self) -> list[int]:
        """返回当前生效的播放顺序（资源索引列表）。"""
        if self._shuffle:
            return list(self._shuffle_order)
        return list(range(len(self._items)))

    def _position_in_order(self, order: list[int]) -> int:
        return order.index(self._index) if self._index in order else -1

    # ------------------------------------------------------------------
    # 队列维护
    # ------------------------------------------------------------------
    def add(self, resources: Iterable[PlaybackResource]) -> None:
        """批量追加资源。若此前无当前项，则把首个新资源设为当前。"""
        had_current = self._index >= 0
        for resource in resources:
            self._items.append(resource)
        if not had_current and self._items:
            self._index = 0
        self._rebuild_order()

    def add_one(self, resource: PlaybackResource) -> None:
        """追加单个资源。"""
        self.add([resource])

    def remove(self, index: int) -> PlaybackResource | None:
        """移除指定位置的资源，返回被移除项；索引非法时返回 None。"""
        if not 0 <= index < len(self._items):
            return None
        removed = self._items.pop(index)
        if self._index == index:
            # 指向被移除项时，顺延到下一项；若移除的是末项则回退到新末项
            self._index = index if index < len(self._items) else len(self._items) - 1
        elif self._index > index:
            self._index -= 1
        self._rebuild_order()
        return removed

    def move(self, old: int, new: int) -> bool:
        """把资源从 old 位置移动到 new 位置；成功返回 True。"""
        size = len(self._items)
        if not (0 <= old < size and 0 <= new < size):
            return False
        item = self._items.pop(old)
        self._items.insert(new, item)
        if self._index == old:
            self._index = new
        elif old < self._index <= new:
            self._index -= 1
        elif new <= self._index < old:
            self._index += 1
        self._rebuild_order()
        return True

    def clear(self) -> None:
        """清空队列并重置当前项。"""
        self._items.clear()
        self._index = -1
        self._shuffle_order = []

    # ------------------------------------------------------------------
    # 导航
    # ------------------------------------------------------------------
    def next(self, mode: RepeatMode = RepeatMode.OFF) -> PlaybackResource | None:
        """按循环模式前进一项。

        - ONE：始终重播当前项（无当前项则从队首开始）。
        - ALL：到队尾后回到队首。
        - OFF：到队尾后返回 None，表示自然结束。
        """
        if not self._items:
            return None

        if mode == RepeatMode.ONE:
            if self.current() is not None:
                return self.current()
            order = self._order()
            self._index = order[0]
            return self.current()

        order = self._order()
        pos = self._position_in_order(order)
        if pos < 0:
            self._index = order[0]
            return self.current()

        next_pos = pos + 1
        if next_pos < len(order):
            self._index = order[next_pos]
            return self.current()

        # 已越过队尾
        if mode == RepeatMode.ALL:
            self._index = order[0]
            return self.current()
        return None

    def previous(self) -> PlaybackResource | None:
        """后退一项；在队首时回到队尾（与循环模式无关）。"""
        if not self._items:
            return None

        order = self._order()
        pos = self._position_in_order(order)
        if pos < 0:
            self._index = order[0]
            return self.current()

        prev_pos = pos - 1
        self._index = order[prev_pos] if prev_pos >= 0 else order[-1]
        return self.current()

    def set_shuffle(self, enabled: bool) -> None:
        """开关随机播放，并据此重建播放顺序。"""
        self._shuffle = bool(enabled)
        self._rebuild_order()

    def set_index(self, index: int) -> None:
        """按资源索引设置当前项；越界时清空当前项。"""
        self._index = index if 0 <= index < len(self._items) else -1

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def current(self) -> PlaybackResource | None:
        """返回当前资源，无当前项时为 None。"""
        return self._items[self._index] if 0 <= self._index < len(self._items) else None

    def items(self) -> list[PlaybackResource]:
        """返回资源列表的浅拷贝，避免外部直接修改内部状态。"""
        return list(self._items)

    @property
    def index(self) -> int:
        """当前资源在队列中的位置（-1 表示无当前项）。"""
        return self._index

    def count(self) -> int:
        """队列中的资源数量。"""
        return len(self._items)

    @property
    def shuffle(self) -> bool:
        """是否开启随机播放。"""
        return self._shuffle
