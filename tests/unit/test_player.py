"""播放器单元测试。

PlaybackQueue 的逻辑为纯 Python，全部覆盖；QtAudioEngine 只在 offscreen
模式下测试构造、初始状态、接口签名与音量/速率设置，不做真实播放或联网。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import inspect
import random

import pytest

from core.domain.enums import ContentType, PlaybackState, SourceType
from core.interfaces import Player, PlaybackResource
from player import PlaybackQueue, PlayerManager, QtAudioEngine, RepeatMode


def _res(name: str) -> PlaybackResource:
    """构造一个仅用于测试的最小播放资源。"""
    return PlaybackResource(
        url=f"https://example.invalid/{name}.mp3",
        title=name,
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
    )


# ----------------------------------------------------------------------
# PlaybackQueue：确定性逻辑
# ----------------------------------------------------------------------
def test_add_count_index_and_current():
    q = PlaybackQueue()
    assert q.count() == 0
    assert q.index == -1
    assert q.current() is None
    assert q.items() == []

    a, b, c = _res("a"), _res("b"), _res("c")
    q.add_one(a)
    assert q.count() == 1
    assert q.index == 0
    assert q.current() is a

    q.add([b, c])
    assert q.count() == 3
    assert q.items() == [a, b, c]
    assert q.current() is a  # 已有当前项，追加不改变当前项


def test_remove_adjusts_current():
    a, b, c = _res("a"), _res("b"), _res("c")
    q = PlaybackQueue([a, b, c])
    assert q.remove(1) is b
    assert q.items() == [a, c]
    assert q.index == 0

    assert q.remove(0) is a
    assert q.items() == [c]
    assert q.current() is c

    assert q.remove(99) is None
    assert q.count() == 1


def test_remove_last_resets_index():
    q = PlaybackQueue([_res("a")])
    assert q.remove(0) is not None
    assert q.count() == 0
    assert q.index == -1
    assert q.current() is None


def test_move_updates_current():
    a, b, c, d = (_res(x) for x in "abcd")
    q = PlaybackQueue([a, b, c, d])
    assert q.index == 0

    assert q.move(0, 2) is True
    assert q.items() == [b, c, a, d]
    assert q.index == 2
    assert q.current() is a

    q.set_index(1)  # c
    assert q.move(1, 3) is True
    assert q.items() == [b, a, d, c]
    assert q.index == 3
    assert q.current() is c

    assert q.move(-1, 0) is False
    assert q.move(0, 99) is False


def test_next_repeat_off_stops_at_end():
    a, b, c = _res("a"), _res("b"), _res("c")
    q = PlaybackQueue([a, b, c])
    assert q.next(RepeatMode.OFF) is b
    assert q.next(RepeatMode.OFF) is c
    assert q.next(RepeatMode.OFF) is None
    assert q.current() is c
    assert q.index == 2


def test_next_repeat_all_wraps():
    a, b, c = _res("a"), _res("b"), _res("c")
    q = PlaybackQueue([a, b, c])
    q.set_index(2)
    assert q.next(RepeatMode.ALL) is a
    assert q.index == 0
    assert q.next(RepeatMode.ALL) is b


def test_next_repeat_one_replays_current():
    a, b, c = _res("a"), _res("b"), _res("c")
    q = PlaybackQueue([a, b, c])
    q.set_index(1)
    assert q.next(RepeatMode.ONE) is b
    assert q.next(RepeatMode.ONE) is b
    assert q.index == 1


def test_previous_wraps_to_end():
    a, b, c = _res("a"), _res("b"), _res("c")
    q = PlaybackQueue([a, b, c])
    assert q.previous() is c  # 队首后退 -> 队尾
    assert q.index == 2
    assert q.previous() is b
    assert q.previous() is a
    assert q.index == 0


def test_set_index_and_current():
    a, b, c = _res("a"), _res("b"), _res("c")
    q = PlaybackQueue([a, b, c])
    q.set_index(2)
    assert q.current() is c
    q.set_index(99)
    assert q.index == -1
    assert q.current() is None


def test_clear():
    q = PlaybackQueue([_res("a"), _res("b")])
    q.clear()
    assert q.count() == 0
    assert q.index == -1
    assert q.items() == []
    assert q.next(RepeatMode.ALL) is None
    assert q.previous() is None


def test_empty_queue_navigation():
    q = PlaybackQueue()
    assert q.count() == 0
    assert q.current() is None
    assert q.next(RepeatMode.OFF) is None
    assert q.previous() is None


def test_shuffle_is_deterministic_with_seeded_rng():
    expected = list(range(5))
    random.Random(7).shuffle(expected)

    items = [_res(str(i)) for i in range(5)]
    q = PlaybackQueue(rng=random.Random(7))
    q.add(items)
    q.set_shuffle(True)

    assert q.shuffle is True
    assert q.current() is items[0]  # 开启随机不改变当前项

    pos = expected.index(0)
    assert q.next(RepeatMode.ALL) is items[expected[(pos + 1) % 5]]
    assert q.previous() is items[0]  # 沿同一随机顺序回退

    q.set_shuffle(False)
    assert q.current() is items[0]
    assert q.next(RepeatMode.OFF) is items[1]  # 关闭后恢复自然顺序


# ----------------------------------------------------------------------
# QtAudioEngine（仅构造 / 接口 / 非播放调用，绝不触发真实播放或事件循环）
# ----------------------------------------------------------------------
@pytest.fixture(scope="module")
def qt_app():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def test_engine_construction_and_initial_state(qt_app):
    engine = QtAudioEngine()
    assert isinstance(engine, Player)
    assert engine.get_state() is PlaybackState.STOPPED
    assert engine.get_position_ms() == 0


def test_engine_signals_exist(qt_app):
    engine = QtAudioEngine()
    for name in (
        "positionChanged",
        "durationChanged",
        "stateChanged",
        "errorOccurred",
        "mediaStatusChanged",
    ):
        assert hasattr(engine, name), name


def test_engine_interface_method_signatures(qt_app):
    expected = {
        "play": ("resource",),
        "pause": (),
        "resume": (),
        "stop": (),
        "seek": ("position_ms",),
        "set_volume": ("volume",),
        "set_rate": ("rate",),
        "get_state": (),
        "get_position_ms": (),
    }
    engine = QtAudioEngine()
    for name, params in expected.items():
        method = getattr(engine, name)
        assert callable(method), name
        assert tuple(inspect.signature(method).parameters) == params, name


def test_engine_set_volume_and_rate_do_not_raise(qt_app):
    engine = QtAudioEngine()
    engine.set_volume(0.0)
    engine.set_volume(0.5)
    engine.set_volume(2.0)   # 越界值被钳制，不应抛错
    engine.set_rate(1.0)
    engine.set_rate(1.5)


def test_manager_construction(qt_app):
    manager = PlayerManager()
    assert manager.get_state() is PlaybackState.STOPPED
    assert isinstance(manager.get_queue(), PlaybackQueue)
    assert manager.repeat_mode is RepeatMode.OFF
    assert manager.current is None
