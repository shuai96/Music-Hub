"""真实 QtAudioEngine 的有界 offscreen 播放测试。

不使用任何播放替身：直接构造 QMediaPlayer + QAudioOutput，播放一个用标准库
现场生成的短 WAV，通过 processEvents() 短轮询推进 Qt 事件，全程不进入
app.exec()、不联网、不依赖声卡，因此不断言可听声音。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import math
import struct
import time
import wave
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QUrl
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication

from core.domain.enums import ContentType, PlaybackState, SourceType
from core.interfaces import PlaybackResource
from player import QtAudioEngine


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def _write_tone_wav(path: Path, seconds: float = 0.3, rate: int = 8000) -> Path:
    """用标准库生成一段 16-bit 单声道正弦波 WAV（无需外部音频文件）。"""
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = bytearray()
        for i in range(int(rate * seconds)):
            sample = int(32767 * 0.2 * math.sin(2 * math.pi * 440.0 * i / rate))
            frames.extend(struct.pack("<h", sample))
        wav.writeframes(bytes(frames))
    return path


def _pump_events(seconds: float) -> None:
    """在有限时间内驱动 Qt 事件循环，绝不调用 app.exec()。"""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)
        QCoreApplication.processEvents()


def _resource(url: str) -> PlaybackResource:
    return PlaybackResource(
        url=url,
        title="test",
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
    )


def test_real_engine_plays_local_wav_offscreen(qt_app, tmp_path):
    """真实引擎能加载并推进本地 file:// WAV，且静音/音量为安全值。"""
    wav_path = _write_tone_wav(tmp_path / "tone.wav")

    engine = QtAudioEngine()
    states = []
    errors = []
    engine.stateChanged.connect(lambda state: states.append(state))
    engine.errorOccurred.connect(lambda message: errors.append(message))

    engine.play(_resource(wav_path.as_uri()))

    # 播放仅 0.3s，状态机可能很快走到 STOPPED；轮询期间记录最大位置。
    max_position = 0
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        max_position = max(max_position, engine.get_position_ms())
        time.sleep(0.01)
        QCoreApplication.processEvents()
        max_position = max(max_position, engine.get_position_ms())

    assert engine._player.source().scheme() == "file"
    assert engine._audio.isMuted() is False
    assert engine._audio.volume() > 0
    # 离屏环境下 PLAYING 可能一闪而过，接受观测到 PLAYING 或位置推进作为证据。
    assert PlaybackState.PLAYING in states or max_position > 0
    assert errors == []
    assert engine.last_error is None

    engine.stop()


def test_real_engine_emits_error_for_invalid_url(qt_app):
    """构造出的 QUrl 无效时，必须走引擎错误出口而不是静默返回。"""
    bad_url = "http://%"  # Qt 判定为 invalid（非法主机名 %）
    assert QUrl(bad_url).isValid() is False  # 自证用例前提，避免 Qt 行为漂移

    engine = QtAudioEngine()
    errors = []
    engine.errorOccurred.connect(lambda message: errors.append(message))

    engine.play(_resource(bad_url))

    QCoreApplication.processEvents()
    assert errors
    assert engine.get_state() is PlaybackState.ERROR
    assert engine.last_error is not None


def test_real_engine_surfaces_invalid_media_status(qt_app, tmp_path):
    """合法 QUrl 但媒体打不开时，InvalidMedia 也应触发 errorOccurred。"""
    engine = QtAudioEngine()
    errors = []
    engine.errorOccurred.connect(lambda message: errors.append(message))

    missing_url = (tmp_path / "missing.wav").as_uri()
    engine.play(_resource(missing_url))

    _pump_events(0.8)
    assert errors
    assert engine.get_state() is PlaybackState.ERROR
