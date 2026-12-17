"""正在播放页：全屏播放视图，含封面、曲目信息、传输控制、进度与同步滚动歌词。

法律边界：歌词仅来自本地 .lrc 旁文件或音频内嵌标签（见 LyricsService），
绝不访问任何网络歌词接口。封面只在本地文件或 ``file://`` URI 时从磁盘读取，
``http(s)`` 链接一律只显示占位符，不发起任何网络请求。
"""

from __future__ import annotations

import bisect
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.services.lyrics_service import LyricLine, LyricsService
from ui.pages.base_page import BasePage


def _format_time(ms: int) -> str:
    """把毫秒格式化为 ``mm:ss``。"""
    total = max(0, int(ms or 0)) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


def _clear_layout(layout) -> None:
    """清空布局中的全部控件（含嵌套布局），供重建歌词列表时复用。"""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class NowPlayingPage(BasePage):
    """全屏播放视图：曲目信息 + 传输控制 + 进度 + 同步滚动歌词。"""

    EMPTY_NO_TRACK = "尚未播放"
    EMPTY_NO_LYRICS = "暂无歌词（本地 .lrc 或内嵌歌词可显示）"

    def __init__(self, player):
        super().__init__("正在播放")
        self.player = player

        # 供测试与 UI 查询的公开状态
        self._lyrics: list[LyricLine] = []
        self._times: list[int] = []
        self.lyric_labels: list[QLabel] = []
        self.active_lyric_index = -1
        self._duration_ms = 0
        self._position_ms = 0

        self.init_ui()
        self.connect_player()

        # 进入页面时若已有当前曲目，初始化其信息与歌词
        if getattr(self.player, "current", None) is not None:
            self._on_current_changed(self.player.current)

    # ------------------------------------------------------------------
    # 界面构造
    # ------------------------------------------------------------------
    def init_ui(self):
        # 大封面占位：本地图片可显示，否则显示主题字形
        self.cover_placeholder = QLabel("♫")
        self.cover_placeholder.setObjectName("cover_placeholder")
        self.cover_placeholder.setFixedSize(200, 200)
        self.cover_placeholder.setScaledContents(True)
        self.cover_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.layout.addWidget(
            self.cover_placeholder, alignment=Qt.AlignmentFlag.AlignCenter
        )

        # 标题 / 艺术家
        self.title_label = QLabel(self.EMPTY_NO_TRACK)
        self.title_label.setObjectName("player_title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.artist_label = QLabel("")
        self.artist_label.setObjectName("description")
        self.artist_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.layout.addWidget(self.title_label)
        self.layout.addWidget(self.artist_label)

        # 传输控制：上一首 / 播放暂停 / 下一首
        controls = QHBoxLayout()
        controls.setSpacing(20)
        controls.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.previous_button = QPushButton("◀◀")
        self.previous_button.setObjectName("transport_button")
        self.play_button = QPushButton("▶")
        self.play_button.setObjectName("play_button")
        self.next_button = QPushButton("▶▶")
        self.next_button.setObjectName("transport_button")
        for button in (self.previous_button, self.play_button, self.next_button):
            controls.addWidget(button)
        self.layout.addLayout(controls)

        # 进度：已用时间 + 滑块 + 总时间
        progress_row = QHBoxLayout()
        progress_row.setSpacing(10)
        self.elapsed_label = QLabel("00:00")
        self.elapsed_label.setObjectName("time_label")
        self.progress_slider = QSlider(Qt.Orientation.Horizontal)
        self.progress_slider.setObjectName("progress_slider")
        self.progress_slider.setRange(0, 100)
        self.progress_slider.setValue(0)
        self.total_label = QLabel("00:00")
        self.total_label.setObjectName("time_label")
        progress_row.addWidget(self.elapsed_label)
        progress_row.addWidget(self.progress_slider, 1)
        progress_row.addWidget(self.total_label)
        self.layout.addLayout(progress_row)

        # 歌词状态标签：空歌词提示与错误信息
        self.status_label = QLabel(self.EMPTY_NO_TRACK)
        self.status_label.setObjectName("description")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)

        # 可滚动歌词面板
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("results_scroll")
        self.scroll_area.setWidgetResizable(True)
        self.results_widget = QWidget()
        self.results_widget.setObjectName("results_widget")
        self.lyrics_layout = QVBoxLayout(self.results_widget)
        self.lyrics_layout.setContentsMargins(12, 12, 12, 12)
        self.lyrics_layout.setSpacing(12)
        self.lyrics_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll_area.setWidget(self.results_widget)

        self.layout.addWidget(self.status_label)
        self.layout.addWidget(self.scroll_area, 1)

    # ------------------------------------------------------------------
    # 信号接线
    # ------------------------------------------------------------------
    def connect_player(self):
        # 控件 -> 播放器
        self.play_button.clicked.connect(self._on_play_clicked)
        self.previous_button.clicked.connect(self._on_previous_clicked)
        self.next_button.clicked.connect(self._on_next_clicked)
        self.progress_slider.valueChanged.connect(self._on_progress_value_changed)

        if self.player is None:
            return

        # 播放器 -> 控件
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.stateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_error)
        if hasattr(self.player, "currentChanged"):
            self.player.currentChanged.connect(self._on_current_changed)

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

    def _on_progress_value_changed(self, value: int):
        # 程序性 setValue 在 _on_position 中已 blockSignals，不会进入这里；
        # 这里只响应真实用户拖动，且无当前曲目时不跳转。
        if getattr(self.player, "current", None) is None:
            return
        self._call("seek", int(value))

    # ------------------------------------------------------------------
    # 播放器 -> 控件
    # ------------------------------------------------------------------
    def _on_position(self, position_ms: int):
        """更新已用时间与歌词高亮；进度条程序性回写不触发 seek。"""
        position = max(0, int(position_ms))
        self._position_ms = position
        self.elapsed_label.setText(_format_time(position))

        self.progress_slider.blockSignals(True)
        try:
            self.progress_slider.setValue(
                min(position, self.progress_slider.maximum())
            )
        finally:
            self.progress_slider.blockSignals(False)

        self._update_active_lyric(position)

    def _on_duration(self, duration_ms: int):
        """缓存时长（播放器无 get_duration_ms），更新总时间与滑块范围。"""
        duration = max(0, int(duration_ms or 0))
        self._duration_ms = duration
        self.progress_slider.blockSignals(True)
        try:
            self.progress_slider.setRange(0, duration if duration > 0 else 100)
        finally:
            self.progress_slider.blockSignals(False)
        self.total_label.setText(_format_time(duration))

    def _on_state(self, state):
        """根据播放状态切换播放/暂停图标。"""
        value = getattr(state, "value", state)
        self.play_button.setText("❚❚" if value == "playing" else "▶")

    def _on_error(self, message: str):
        self.status_label.setText(f"播放错误: {message}")

    def _on_current_changed(self, resource):
        """当前曲目变化时重建信息、封面与歌词；None 表示停止播放。"""
        if resource is None:
            self._clear_track()
            return

        self.title_label.setText(getattr(resource, "title", "") or "未知曲目")
        source = getattr(resource, "source", None)
        source_text = getattr(source, "value", "") or str(source or "")
        self.artist_label.setText(getattr(resource, "artist", "") or source_text)

        self._set_cover(getattr(resource, "cover_url", None))
        self._on_duration(getattr(resource, "duration_ms", 0) or 0)
        self._load_lyrics(resource)
        self._on_position(0)

    def _clear_track(self):
        """清空曲目展示，回到“尚未播放”空状态。"""
        self.title_label.setText(self.EMPTY_NO_TRACK)
        self.artist_label.setText("")
        self.cover_placeholder.setText("♫")
        self.cover_placeholder.setPixmap(QPixmap())
        self._clear_lyrics()
        self.status_label.setText(self.EMPTY_NO_TRACK)
        self._position_ms = 0
        self.elapsed_label.setText(_format_time(0))
        self._on_duration(0)

    # ------------------------------------------------------------------
    # 封面
    # ------------------------------------------------------------------
    @staticmethod
    def _local_cover_path(cover_url: str | None) -> Path | None:
        """把本地路径或 ``file://`` URI 转为 Path；网络地址返回 None。"""
        if not cover_url:
            return None
        raw = str(cover_url)
        try:
            parsed = urlparse(raw)
        except ValueError:
            return None
        if parsed.scheme in ("http", "https"):
            return None
        if parsed.scheme == "file":
            return Path(url2pathname(unquote(parsed.path)))
        # 单字母 scheme 视为 Windows 盘符；其它非空 scheme 视为网络地址。
        if parsed.scheme and len(parsed.scheme) > 1:
            return None
        return Path(raw)

    def _set_cover(self, cover_url: str | None):
        """仅从本地图片加载封面，网络链接与其它情况显示占位字形。"""
        self.cover_placeholder.setText("♫")
        self.cover_placeholder.setPixmap(QPixmap())
        local = self._local_cover_path(cover_url)
        if local is not None:
            try:
                if local.is_file():
                    pixmap = QPixmap(str(local))
                    if not pixmap.isNull():
                        self.cover_placeholder.setText("")
                        self.cover_placeholder.setPixmap(pixmap)
                        return
            except OSError:
                pass
        # 占位字形保留（上面已设置）

    # ------------------------------------------------------------------
    # 歌词
    # ------------------------------------------------------------------
    def _clear_lyrics(self):
        """清空歌词行与高亮状态。"""
        _clear_layout(self.lyrics_layout)
        self._lyrics = []
        self._times = []
        self.lyric_labels = []
        self.active_lyric_index = -1

    def _load_lyrics(self, resource):
        """从本地歌词服务读取并重建歌词行；无歌词时显示提示。"""
        self._clear_lyrics()
        try:
            lines = LyricsService().load(resource)
        except Exception as exc:  # 歌词读取失败不应让界面崩溃
            self.status_label.setText(f"歌词读取失败: {exc}")
            return

        self._lyrics = list(lines or [])
        if not self._lyrics:
            self.status_label.setText(self.EMPTY_NO_LYRICS)
            return

        self.status_label.setText("")
        self._times = [line.time_ms for line in self._lyrics]
        for line in self._lyrics:
            label = QLabel(line.text)
            label.setObjectName("lyric_line")
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.lyrics_layout.addWidget(label)
            self.lyric_labels.append(label)
        self.lyrics_layout.addStretch()

    def _update_active_lyric(self, position_ms: int):
        """高亮当前时间所在歌词行，并把该行滚动到视野中央。"""
        if not self._lyrics:
            return

        # 活跃行 = 最后一个 time_ms <= position_ms 的行（bisect 实现）。
        index = bisect.bisect_right(self._times, position_ms) - 1
        if index == self.active_lyric_index:
            return

        previous = self.active_lyric_index
        if 0 <= previous < len(self.lyric_labels):
            label = self.lyric_labels[previous]
            label.setObjectName("lyric_line")
            self._refresh_style(label)

        self.active_lyric_index = index
        if 0 <= index < len(self.lyric_labels):
            label = self.lyric_labels[index]
            label.setObjectName("lyric_line_active")
            self._refresh_style(label)
            self._scroll_to_label(label)

    @staticmethod
    def _refresh_style(widget: QWidget):
        """objectName 变化后强制重新应用 QSS。"""
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()

    def _scroll_to_label(self, label: QLabel):
        """把目标歌词行居中显示，滚动值做上下界钳制。"""
        bar = self.scroll_area.verticalScrollBar()
        if bar.maximum() <= 0:
            return
        viewport_height = self.scroll_area.viewport().height()
        target = label.geometry().center().y() - viewport_height // 2
        bar.setValue(max(0, min(target, bar.maximum())))
