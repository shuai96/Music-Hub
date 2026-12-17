"""底部播放控制条：把界面控件与 :class:`PlayerManager` 双向绑定。

所有控件默认启用；点击按钮调用管理器方法，管理器信号反过来更新进度条、
音量与状态标签。构造阶段不触发任何播放或网络请求。
视觉部分（封面占位、传输按钮、时间标签）均为纯展示，不改变原有信号逻辑。
"""

from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout,
    QLabel, QPushButton, QSlider
)
from PySide6.QtCore import Qt, Signal


def _format_time(ms: int) -> str:
    """把毫秒格式化为 ``m:ss``，用于播放条时间标签。"""
    total = max(0, int(ms or 0)) // 1000
    return f"{total // 60}:{total % 60:02d}"


class PlayerBar(QWidget):
    """展示当前曲目并驱动播放器的控制条。"""

    # 用户请求展开「正在播放」详情页（由 MainWindow 负责切换页面）。
    open_now_playing = Signal()

    def __init__(self, player=None):
        super().__init__()
        self.setObjectName("player_bar")
        self.player = player

        self.setFixedHeight(96)
        self._updating_progress = False
        self._position_ms = 0
        self._duration_ms = 0
        self.init_ui()
        self.connect_player()

    def init_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 12, 24, 12)
        layout.setSpacing(18)

        # 左侧：封面占位 + 当前播放内容
        left = QHBoxLayout()
        left.setSpacing(12)

        self.cover = QLabel("♫")
        self.cover.setObjectName("cover_placeholder")
        self.cover.setFixedSize(52, 52)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(3)

        self.title = QLabel("尚未播放")
        self.title.setObjectName("player_title")

        self.subtitle = QLabel("选择音乐、有声书或播客开始播放")
        self.subtitle.setObjectName("player_subtitle")

        info_layout.addStretch()
        info_layout.addWidget(self.title)
        info_layout.addWidget(self.subtitle)
        info_layout.addStretch()

        left.addWidget(self.cover)
        left.addLayout(info_layout)
        layout.addLayout(left, 3)

        # 中间：播放控制 + 进度
        control_layout = QVBoxLayout()
        control_layout.setSpacing(6)

        buttons_layout = QHBoxLayout()
        buttons_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        buttons_layout.setSpacing(14)

        self.previous_btn = QPushButton("◀◀")
        self.play_btn = QPushButton("▶")
        self.next_btn = QPushButton("▶▶")
        self.now_playing_btn = QPushButton("⌃")

        self.play_btn.setObjectName("play_button")
        self.previous_btn.setObjectName("transport_button")
        self.next_btn.setObjectName("transport_button")
        self.now_playing_btn.setObjectName("transport_button")
        self.now_playing_btn.setToolTip("展开正在播放")

        for button in (
            self.previous_btn,
            self.play_btn,
            self.next_btn,
            self.now_playing_btn,
        ):
            buttons_layout.addWidget(button)

        self.elapsed_label = QLabel("0:00")
        self.elapsed_label.setObjectName("time_label")
        self.elapsed_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self.progress = QSlider(Qt.Orientation.Horizontal)
        self.progress.setObjectName("progress_slider")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(16)

        self.total_label = QLabel("0:00")
        self.total_label.setObjectName("time_label")

        progress_layout = QHBoxLayout()
        progress_layout.setSpacing(10)
        progress_layout.addWidget(self.elapsed_label)
        progress_layout.addWidget(self.progress, 1)
        progress_layout.addWidget(self.total_label)

        control_layout.addLayout(buttons_layout)
        control_layout.addLayout(progress_layout)
        layout.addLayout(control_layout, 4)

        # 右侧：音量
        volume_layout = QHBoxLayout()
        volume_layout.setSpacing(8)

        volume_icon = QLabel("♫")
        volume_icon.setObjectName("volume_icon")

        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setObjectName("volume_slider")
        self.volume.setRange(0, 100)
        self.volume.setValue(70)
        self.volume.setFixedWidth(92)
        self.volume.setFixedHeight(16)

        volume_layout.addWidget(volume_icon)
        volume_layout.addWidget(self.volume)
        layout.addLayout(volume_layout, 2)

    # ------------------------------------------------------------------
    # 信号接线
    # ------------------------------------------------------------------
    def connect_player(self):
        """连接控件点击/滑动与播放器信号；无播放器时保持静态可用状态。"""
        self.play_btn.clicked.connect(self._on_play_clicked)
        self.previous_btn.clicked.connect(self._on_previous_clicked)
        self.next_btn.clicked.connect(self._on_next_clicked)
        self.now_playing_btn.clicked.connect(self.open_now_playing.emit)
        self.progress.valueChanged.connect(self._on_progress_changed)
        self.volume.valueChanged.connect(self._on_volume_changed)

        if self.player is None:
            return

        self.player.positionChanged.connect(self._on_position_changed)
        self.player.durationChanged.connect(self._on_duration_changed)
        self.player.stateChanged.connect(self._on_state_changed)
        self.player.errorOccurred.connect(self._on_error)
        if hasattr(self.player, "currentChanged"):
            self.player.currentChanged.connect(self._on_current_changed)

        # 用当前滑块值初始化播放器音量（用户尚未交互，不发通知）。
        self._call("set_volume", self.volume.value() / 100.0)

    def _call(self, name: str, *args):
        """安全调用播放器方法：未注入或方法缺失时静默返回。"""
        if self.player is None:
            return None
        method = getattr(self.player, name, None)
        if callable(method):
            return method(*args)
        return None

    # ------------------------------------------------------------------
    # 控件 -> 播放器
    # ------------------------------------------------------------------
    def _on_play_clicked(self):
        self._call("toggle_pause")

    def _on_previous_clicked(self):
        self._call("play_previous")

    def _on_next_clicked(self):
        self._call("play_next")

    def _on_progress_changed(self, value: int):
        # 程序性 setValue 引起的回读不触发 seek；无当前曲目时也不跳转。
        if self._updating_progress or self.player is None:
            return
        if getattr(self.player, "current", None) is None:
            return
        self._call("seek", int(value))

    def _on_volume_changed(self, value: int):
        self._call("set_volume", value / 100.0)

    # ------------------------------------------------------------------
    # 播放器 -> 控件
    # ------------------------------------------------------------------
    def _on_position_changed(self, position_ms: int):
        if self._updating_progress:
            return
        self._updating_progress = True
        try:
            position = max(0, int(position_ms))
            self._position_ms = position
            self.progress.setValue(position)
        finally:
            self._updating_progress = False
        self._update_time_labels()

    def _on_duration_changed(self, duration_ms: int):
        duration = max(0, int(duration_ms))
        self._duration_ms = duration
        self.progress.setRange(0, duration if duration > 0 else 100)
        self._on_position_changed(self._call("get_position_ms") or 0)
        self._update_time_labels()

    def _update_time_labels(self):
        """根据当前进度与时长刷新时间显示。"""
        self.elapsed_label.setText(_format_time(self._position_ms))
        self.total_label.setText(_format_time(self._duration_ms))

    def _on_state_changed(self, state):
        value = getattr(state, "value", state)
        # 播放中显示暂停图标，其余状态显示播放图标。
        self.play_btn.setText("❚❚" if value == "playing" else "▶")

    def _on_current_changed(self, resource):
        if resource is None:
            self.title.setText("尚未播放")
            self.subtitle.setText("选择音乐、有声书或播客开始播放")
            return
        self.title.setText(getattr(resource, "title", "") or "未知曲目")
        source = getattr(resource, "source", None)
        source_text = getattr(source, "value", "") or str(source or "")
        self.subtitle.setText(source_text)

    def _on_error(self, message: str):
        self.subtitle.setText(f"播放错误: {message}")
