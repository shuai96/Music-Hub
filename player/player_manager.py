"""高层播放器管理器：组合播放引擎与播放队列，供 UI 绑定。

本类本身不渲染界面，保持可独立使用；UI 只需连接其信号并调用公开方法。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtMultimedia import QMediaPlayer

from app.logging_config import get_logger
from core.domain.enums import PlaybackState
from core.interfaces import PlaybackResource

from .playback_queue import PlaybackQueue, RepeatMode
from .qt_engine import QtAudioEngine

logger = get_logger("player.manager")


class PlayerManager(QObject):
    """把 :class:`QtAudioEngine` 与 :class:`PlaybackQueue` 组合成统一 API。"""

    # 转发引擎信号
    positionChanged = Signal(int)
    durationChanged = Signal(int)
    stateChanged = Signal(object)
    errorOccurred = Signal(str)
    # 管理器自身信号
    queueChanged = Signal()
    currentChanged = Signal(object)  # 承载 PlaybackResource 或 None

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

        self._engine = QtAudioEngine(parent=self)
        self._queue = PlaybackQueue()
        self._repeat_mode = RepeatMode.OFF
        self._current: PlaybackResource | None = None

        # 引擎信号 -> 管理器信号
        self._engine.positionChanged.connect(self.positionChanged.emit)
        self._engine.durationChanged.connect(self.durationChanged.emit)
        self._engine.stateChanged.connect(self.stateChanged.emit)
        self._engine.errorOccurred.connect(self._on_engine_error)
        # 媒体结束 -> 按循环模式自动播放下一首
        self._engine.mediaStatusChanged.connect(self._on_media_status)

    # ------------------------------------------------------------------
    # 播放控制
    # ------------------------------------------------------------------
    def play_resource(self, resource: PlaybackResource) -> None:
        """立即播放指定资源，不改动队列。"""
        logger.info(
            "管理器请求播放: title=%s, source=%s, url=%s",
            resource.title,
            resource.source,
            resource.url,
        )
        self._engine.play(resource)
        self._set_current(resource)

    def enqueue(self, resources) -> None:
        """把资源加入播放队列。"""
        self._queue.add(resources)
        self.queueChanged.emit()

    def toggle_pause(self) -> None:
        """播放/暂停切换；停止状态下从队列当前项恢复播放。"""
        state = self.get_state()
        if state == PlaybackState.PLAYING:
            self._engine.pause()
        elif state == PlaybackState.PAUSED:
            self._engine.resume()
        else:
            current = self._queue.current()
            if current is not None:
                self.play_resource(current)
            else:
                self.play_next()

    def play_next(self, preserve_current_on_end: bool = False) -> PlaybackResource | None:
        """播放下一首；repeat=OFF 到队尾时停止。

        ``preserve_current_on_end`` 供媒体自然结束时调用：此时保留
        ``current`` 让播放条继续显示刚播完的曲目，避免闪回“尚未播放”。
        """
        resource = self._queue.next(self._repeat_mode)
        if resource is None:
            self._engine.stop()
            if not preserve_current_on_end:
                self._set_current(None)
            return None
        logger.info("播放下一首: title=%s", resource.title)
        self._engine.play(resource)
        self._set_current(resource)
        return resource

    def play_previous(self) -> PlaybackResource | None:
        """播放上一首。"""
        resource = self._queue.previous()
        if resource is None:
            return None
        logger.info("播放上一首: title=%s", resource.title)
        self._engine.play(resource)
        self._set_current(resource)
        return resource

    def seek(self, ms: int) -> None:
        """跳转到指定位置（毫秒）。"""
        self._engine.seek(ms)

    def set_volume(self, volume: float) -> None:
        """设置音量 0.0 ~ 1.0。"""
        self._engine.set_volume(volume)

    def set_rate(self, rate: float) -> None:
        """设置播放速率，1.0 为正常速度。"""
        self._engine.set_rate(rate)

    # ------------------------------------------------------------------
    # 队列与状态配置
    # ------------------------------------------------------------------
    def set_repeat_mode(self, mode: RepeatMode) -> None:
        """设置循环模式，影响自动下一首的行为。"""
        self._repeat_mode = mode

    def set_shuffle(self, enabled: bool) -> None:
        """开关随机播放。"""
        self._queue.set_shuffle(enabled)
        self.queueChanged.emit()

    def get_state(self) -> PlaybackState:
        """返回当前播放状态。"""
        return self._engine.get_state()

    def get_position_ms(self) -> int:
        """返回当前播放位置（毫秒）。"""
        return self._engine.get_position_ms()

    def get_queue(self) -> PlaybackQueue:
        """返回底层播放队列对象。"""
        return self._queue

    @property
    def repeat_mode(self) -> RepeatMode:
        """当前循环模式。"""
        return self._repeat_mode

    @property
    def current(self) -> PlaybackResource | None:
        """当前正在播放的资源。"""
        return self._current

    # ------------------------------------------------------------------
    # 内部处理
    # ------------------------------------------------------------------
    def _on_engine_error(self, message: str) -> None:
        """把引擎错误记录到日志并原样转发给 UI（保持信号/语义不变）。"""
        logger.warning("播放错误（已转发给 UI）: %s", message)
        self.errorOccurred.emit(message)

    def _on_media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        """媒体播放结束后自动推进队列。"""
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            # 自然结束时保留当前曲目的显示；显式的“下一首”按钮仍走默认行为。
            self.play_next(preserve_current_on_end=True)

    def _set_current(self, resource: PlaybackResource | None) -> None:
        """更新当前资源并发出 currentChanged 信号。"""
        self._current = resource
        self.currentChanged.emit(resource)
