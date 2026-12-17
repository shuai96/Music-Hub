"""基于 PySide6.QtMultimedia 的播放引擎。

后端采用 QMediaPlayer + QAudioOutput：零新增依赖、合规音源内播。
本模块是唯一持有 Qt 对象与 Qt 信号的实现层，core/ 保持框架无关。

法律边界：引擎只接受统一的 :class:`PlaybackResource` 描述与合法音频 URL，
不解析、不绕过 DRM，不调用任何会员/付费专属播放接口。
"""

from __future__ import annotations

from abc import ABCMeta

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from app.logging_config import get_logger
from core.domain.enums import PlaybackState
from core.errors import PlaybackError
from core.interfaces import PlaybackResource, Player

logger = get_logger("player.qt_engine")

# 播放停滞（LOADING 永不结束）时向 UI 报告的统一文案。
STALL_TIMEOUT_MESSAGE = "播放超时：网络不可达或音频无法加载"

# QObject 的元类（Shiboken）与 ABCMeta 不兼容，需要一个组合元类，
# 才能同时继承 Qt 的 QObject（承载信号）与框架的 Player 抽象接口。
_QObjectABCMeta = type("_QObjectABCMeta", (ABCMeta, type(QObject)), {})


class QtAudioEngine(QObject, Player, metaclass=_QObjectABCMeta):
    """QtMultimedia 播放引擎，实现 :class:`Player` 全部抽象方法。"""

    # 供 UI 消费的 Qt 信号（信号只出现在 player/ 层）
    positionChanged = Signal(int)          # 播放位置变化（毫秒）
    durationChanged = Signal(int)          # 时长变化（毫秒）
    stateChanged = Signal(object)          # 承载 core 的 PlaybackState 枚举
    errorOccurred = Signal(str)            # 面向 UI 的错误描述
    mediaStatusChanged = Signal(object)    # 承载 QMediaPlayer.MediaStatus 枚举

    def __init__(
        self,
        parent: QObject | None = None,
        stall_timeout_ms: int = 8000,
    ) -> None:
        super().__init__(parent)

        # 子对象交给 Qt 父对象管理生命周期，引擎销毁时一并释放
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)

        self._state = PlaybackState.STOPPED
        self._resource: PlaybackResource | None = None
        self._last_error: PlaybackError | None = None

        # 停滞检测：不可达 URL 会让 QMediaPlayer 永远停留在 LOADING，
        # 用单次定时器兜底，超时后主动报错并停止，避免 UI 表现为“卡死”。
        self._stall_timeout_ms = max(0, int(stall_timeout_ms))
        self._stall_timer = QTimer(self)
        self._stall_timer.setSingleShot(True)
        self._stall_timer.timeout.connect(self._on_stall_timeout)
        # 进入终态错误后忽略 Qt 残留的播放状态信号（例如 stop() 触发的
        # StoppedState），否则会把 ERROR 覆盖回 STOPPED。
        self._terminal = False

        # 把底层 Qt 信号转接到引擎自己的信号（统一的类型/语义）
        self._player.positionChanged.connect(self.positionChanged.emit)
        self._player.durationChanged.connect(self.durationChanged.emit)
        self._player.playbackStateChanged.connect(self._on_playback_state)
        self._player.errorOccurred.connect(self._on_error)
        self._player.mediaStatusChanged.connect(self.mediaStatusChanged.emit)
        self._player.mediaStatusChanged.connect(self._on_media_status)

    # ------------------------------------------------------------------
    # Player 接口实现
    # ------------------------------------------------------------------
    def play(self, resource: PlaybackResource) -> None:
        """加载并播放指定资源。"""
        # 每次新的播放请求都重置终态标记并取消上一次的停滞检测。
        self._terminal = False
        self._stall_timer.stop()

        if not resource.url:
            self._fail("播放资源 URL 为空")
            return

        # 构造 QUrl 并记录关键属性，便于无界面环境下诊断“静默不播放”。
        qurl = QUrl(resource.url)
        logger.info(
            "播放请求: title=%s, source=%s, url=%s "
            "(scheme=%s, valid=%s, isLocalFile=%s)",
            resource.title,
            resource.source,
            resource.url,
            qurl.scheme(),
            qurl.isValid(),
            qurl.isLocalFile(),
        )
        if not qurl.isValid():
            self._fail(f"播放资源 URL 无效: {resource.url}（{qurl.errorString()}）")
            return

        # 限制：QMediaPlayer.setSource 不支持自定义 HTTP 请求头。
        # 若描述携带 headers，仅记录告警并以裸 URL 继续播放；
        # 需要鉴权的资源应由提供方给出可直接访问的合法 URL。
        if resource.headers:
            logger.warning(
                "PlaybackResource 携带 %d 个自定义请求头，"
                "QtMultimedia 无法透传，将以裸 URL 播放: %s",
                len(resource.headers),
                resource.title,
            )

        # 防御性硬化：残留的静音或零音量会让播放“成功但听不见”，
        # 在真正 play() 之前显式解除静音并恢复到可听音量。
        self._audio.setMuted(False)
        if self._audio.volume() <= 0.0:
            self._audio.setVolume(0.7)

        self._resource = resource
        self._last_error = None
        self._set_state(PlaybackState.LOADING)
        self._player.setSource(qurl)
        self._player.play()
        # 兜底：若迟迟未进入 PLAYING（也未报错），超时后主动失败并释放 UI。
        if self._stall_timeout_ms > 0:
            self._stall_timer.start(self._stall_timeout_ms)
            logger.info(
                "停滞检测已启动: %d ms (title=%s)",
                self._stall_timeout_ms,
                resource.title,
            )

    def pause(self) -> None:
        """暂停播放。"""
        self._player.pause()

    def resume(self) -> None:
        """从暂停处继续播放。"""
        self._player.play()

    def stop(self) -> None:
        """停止播放并释放媒体资源。"""
        self._stall_timer.stop()
        self._player.stop()
        self._set_state(PlaybackState.STOPPED)

    def seek(self, position_ms: int) -> None:
        """跳转到指定播放位置（毫秒）。"""
        self._player.setPosition(max(0, int(position_ms)))

    def set_volume(self, volume: float) -> None:
        """设置音量，取值范围 0.0 ~ 1.0。"""
        self._audio.setVolume(min(1.0, max(0.0, float(volume))))

    def set_rate(self, rate: float) -> None:
        """设置播放速率，1.0 为正常速度。"""
        # 本版本 PySide6 的接口名为 setPlaybackRate。
        self._player.setPlaybackRate(float(rate))

    def get_state(self) -> PlaybackState:
        """返回当前播放状态。"""
        return self._state

    def get_position_ms(self) -> int:
        """返回当前播放位置（毫秒）。"""
        return int(self._player.position())

    # ------------------------------------------------------------------
    # 内部信号 / 状态处理
    # ------------------------------------------------------------------
    def _on_playback_state(self, qt_state: QMediaPlayer.PlaybackState) -> None:
        """将 Qt 播放状态映射为 core 的 PlaybackState。"""
        # 已进入终态错误：忽略 stop()/底层残留的状态信号，保持 ERROR。
        if self._terminal:
            return

        if qt_state == QMediaPlayer.PlaybackState.PlayingState:
            # 真正开始播放即视为加载成功，撤销停滞检测。
            self._stall_timer.stop()

        mapping = {
            QMediaPlayer.PlaybackState.PlayingState: PlaybackState.PLAYING,
            QMediaPlayer.PlaybackState.PausedState: PlaybackState.PAUSED,
            QMediaPlayer.PlaybackState.StoppedState: PlaybackState.STOPPED,
        }
        self._set_state(mapping.get(qt_state, PlaybackState.STOPPED))

    def _on_error(self, *args) -> None:
        """将 Qt 播放错误映射为 PlaybackError，并以信号通知 UI。

        Qt6 签名为 errorOccurred(Error error, QString errorString)；
        *args 兼容不同 PySide6 版本的参数个数差异。
        """
        if args and args[0] == QMediaPlayer.Error.NoError:
            return

        detail = str(args[1]) if len(args) > 1 else ""
        error_map = {
            QMediaPlayer.Error.NetworkError: "网络错误",
            QMediaPlayer.Error.ResourceError: "资源错误",
            QMediaPlayer.Error.FormatError: "媒体格式错误",
            QMediaPlayer.Error.AccessDeniedError: "访问被拒绝",
        }
        if args:
            reason = error_map.get(args[0], "未知播放错误")
        else:
            reason = "未知播放错误"
        message = f"{reason}: {detail}" if detail else reason
        self._fail(message)

    def _on_media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        """把静默的媒体打开失败（InvalidMedia）映射到统一错误出口。

        某些后端（例如无声卡的无界面环境）只会把媒体置为 ``InvalidMedia``
        而不会触发 ``QMediaPlayer.errorOccurred``；这里补上错误信号。
        若 ``_on_error`` 已经记录过错误则不重复发出，避免 UI 收到重复信号。
        """
        if status == QMediaPlayer.MediaStatus.InvalidMedia and self._last_error is None:
            url = self._resource.url if self._resource else "<无资源>"
            logger.error("媒体打开失败（InvalidMedia）: %s", url)
            self._fail("媒体打开失败（无效媒体）")

    def _on_stall_timeout(self) -> None:
        """停滞超时兜底：报错、切到 ERROR、停止底层播放器。"""
        # 定时器只应在 LOADING 阶段触发；若已播放或已进入错误则忽略。
        if self._terminal or self._state == PlaybackState.PLAYING:
            return
        url = self._resource.url if self._resource else "<无资源>"
        logger.warning(
            "播放停滞超时（%d ms），判定网络不可达或音频无法加载: %s",
            self._stall_timeout_ms,
            url,
        )
        # 先停止底层播放器释放资源，再统一报错。_fail 会置 _terminal，
        # 因此 stop() 触发的 StoppedState 残留信号会被忽略。
        self._player.stop()
        self._fail(STALL_TIMEOUT_MESSAGE)

    def _fail(self, message: str) -> None:
        """统一记录错误、切换状态并发出信号。"""
        self._terminal = True
        self._stall_timer.stop()
        self._last_error = PlaybackError(message)
        logger.warning("播放失败: %s", message)
        self._set_state(PlaybackState.ERROR)
        self.errorOccurred.emit(message)

    def _set_state(self, state: PlaybackState) -> None:
        """更新内部状态并对外发出 stateChanged 信号。"""
        if self._state != state:
            previous = self._state
            self._state = state
            logger.info("播放状态: %s -> %s", previous, state)
        self.stateChanged.emit(state)

    @property
    def last_error(self) -> PlaybackError | None:
        """最近一次播放错误（供上层排查，不抛异常）。"""
        return self._last_error

    @property
    def resource(self) -> PlaybackResource | None:
        """当前加载的播放资源描述。"""
        return self._resource
