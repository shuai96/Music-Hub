"""播放停滞超时回归测试。

覆盖“UI 显示歌名后卡死”的根因：不可达 URL 让 QMediaPlayer 永远停在
LOADING，且不会自动报错。这里验证停滞定时器能兜底报错并切到 ERROR，
同时验证正常本地 WAV 不会被误判为超时。

全程 offscreen、有界轮询 processEvents()，不进入 app.exec()、不访问外网
（仅使用连接会被立即拒绝的 localhost 端口）；不依赖真实声卡，仅断言状态
与信号，不断言可听声音。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import math
import struct
import time
import wave

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from core.domain.enums import ContentType, PlaybackState, SourceType
from core.interfaces import PlaybackResource
from player.qt_engine import STALL_TIMEOUT_MESSAGE, QtAudioEngine


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def _resource(url: str) -> PlaybackResource:
    return PlaybackResource(
        url=url,
        title="timeout-test",
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
    )


def _pump_events(seconds: float) -> None:
    """在给定时长内有界地推进 Qt 事件（含定时器），不用 app.exec()。"""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def _write_tone_wav(path, duration_s: float = 0.3) -> None:
    """用标准库生成一段短 WAV，避免任何外部音源。"""
    sample_rate = 8000
    frames = bytearray()
    for i in range(int(duration_s * sample_rate)):
        value = int(12000 * math.sin(2 * math.pi * 440.0 * i / sample_rate))
        frames += struct.pack("<h", value)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(bytes(frames))


def test_unreachable_url_reports_error_and_does_not_hang(qt_app):
    """不可达 URL 应终止在 ERROR，并停止底层播放器，不再让 UI 卡死。"""
    engine = QtAudioEngine(stall_timeout_ms=200)
    errors = []
    engine.errorOccurred.connect(errors.append)

    # 127.0.0.1:9 连接会被立即拒绝；即使后端静默停在 LOADING，
    # 200ms 的停滞定时器也会兜底报错。
    engine.play(_resource("http://127.0.0.1:9/none.mp3"))
    _pump_events(1.5)

    assert errors, "不可达 URL 未报告任何错误（UI 仍会卡死）"
    assert engine.get_state() is PlaybackState.ERROR
    assert not engine._stall_timer.isActive()


def test_stall_timer_fires_timeout_error(qt_app):
    """直接验证停滞定时器：LOADING 超时后报错、切 ERROR、定时器停摆。"""
    engine = QtAudioEngine(stall_timeout_ms=50)
    errors = []
    engine.errorOccurred.connect(errors.append)

    engine._set_state(PlaybackState.LOADING)
    engine._stall_timer.start(50)
    _pump_events(0.6)

    assert STALL_TIMEOUT_MESSAGE in errors
    assert engine.get_state() is PlaybackState.ERROR
    assert not engine._stall_timer.isActive()


def test_normal_local_wav_does_not_trigger_timeout(qt_app, tmp_path):
    """正常本地 WAV 必须在超时前进入播放，不得误报停滞超时。"""
    wav = tmp_path / "tone.wav"
    _write_tone_wav(wav, duration_s=1.5)

    engine = QtAudioEngine(stall_timeout_ms=300)
    errors = []
    states = []
    engine.errorOccurred.connect(errors.append)
    engine.stateChanged.connect(states.append)

    engine.play(_resource(wav.as_uri()))

    deadline = time.monotonic() + 1.0
    started = False
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if PlaybackState.PLAYING in states or engine.get_position_ms() > 0:
            started = True
            break
        time.sleep(0.01)

    # 再推进一段时间，确认已启动的播放不会在超时点被误判。
    _pump_events(0.4)

    assert started, "本地 WAV 未能进入播放状态"
    assert STALL_TIMEOUT_MESSAGE not in errors
    engine.stop()
