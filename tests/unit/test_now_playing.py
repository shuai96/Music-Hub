"""阶段：正在播放页（滚动歌词）单元测试。

全程 offscreen、无网络、无真实播放：用 FakePlayer 记录方法调用并手动发信号。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from core.domain.enums import ContentType, PlaybackState, SourceType
from core.interfaces import PlaybackResource
from ui.pages.now_playing_page import NowPlayingPage


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


class FakePlayer(QObject):
    """记录调用并发射信号的播放器替身；无 get_duration_ms 方法。"""

    positionChanged = Signal(int)
    durationChanged = Signal(int)
    stateChanged = Signal(object)
    errorOccurred = Signal(str)
    queueChanged = Signal()
    currentChanged = Signal(object)

    def __init__(self):
        super().__init__()
        self.calls = []
        self._current = None

    @property
    def current(self):
        return self._current

    def set_current(self, resource):
        """模拟播放器切换当前曲目，发出 currentChanged。"""
        self._current = resource
        self.currentChanged.emit(resource)

    def play_resource(self, resource):
        self.calls.append(("play_resource", resource))
        self.set_current(resource)

    def toggle_pause(self):
        self.calls.append("toggle_pause")

    def play_next(self):
        self.calls.append("play_next")
        return None

    def play_previous(self):
        self.calls.append("play_previous")
        return None

    def seek(self, ms):
        self.calls.append(("seek", ms))

    def set_volume(self, volume):
        self.calls.append(("volume", volume))

    def get_state(self):
        return PlaybackState.STOPPED

    def get_position_ms(self):
        return 0


def _resource(tmp_path, *, name="song", artist="歌手", with_lyrics=True):
    """构造一个本地播放资源，并按需写入同名 .lrc 旁文件。"""
    audio = tmp_path / f"{name}.mp3"
    audio.write_bytes(b"dummy")
    if with_lyrics:
        (tmp_path / f"{name}.lrc").write_text(
            "[00:00.00]第一句\n[00:05.00]第二句\n[00:10.00]第三句\n",
            encoding="utf-8",
        )
    return PlaybackResource(
        url=audio.as_uri(),
        title="测试曲目",
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
        artist=artist,
        extra={"path": str(audio)},
    )


# ----------------------------------------------------------------------
# 空状态 / 构造
# ----------------------------------------------------------------------
def test_page_constructs_offscreen_with_no_current(qt_app):
    page = NowPlayingPage(FakePlayer())

    assert page.title_label.text() == "尚未播放"
    assert page.artist_label.text() == ""
    assert page.lyric_labels == []
    assert page.active_lyric_index == -1
    assert "尚未播放" in page.status_label.text()
    assert page.play_button.text() == "▶"


# ----------------------------------------------------------------------
# 当前曲目 + 旁文件歌词
# ----------------------------------------------------------------------
def test_current_changed_loads_sidecar_lyrics(qt_app, tmp_path):
    fake = FakePlayer()
    page = NowPlayingPage(fake)

    fake.set_current(_resource(tmp_path))

    assert page.title_label.text() == "测试曲目"
    assert page.artist_label.text() == "歌手"
    assert len(page.lyric_labels) == 3
    assert [label.text() for label in page.lyric_labels] == [
        "第一句", "第二句", "第三句"
    ]
    assert page.status_label.text() == ""


def test_artist_falls_back_to_source_when_empty(qt_app, tmp_path):
    fake = FakePlayer()
    page = NowPlayingPage(fake)

    fake.set_current(_resource(tmp_path, artist=""))

    assert page.artist_label.text() == SourceType.LOCAL.value


# ----------------------------------------------------------------------
# 歌词同步 / 自动滚动
# ----------------------------------------------------------------------
def test_position_advances_active_lyric_and_auto_scrolls(qt_app, tmp_path):
    fake = FakePlayer()
    page = NowPlayingPage(fake)
    fake.set_current(_resource(tmp_path))

    fake.positionChanged.emit(0)
    assert page.active_lyric_index == 0
    assert page.lyric_labels[0].objectName() == "lyric_line_active"

    fake.positionChanged.emit(6000)
    assert page.active_lyric_index == 1
    assert page.lyric_labels[0].objectName() == "lyric_line"
    assert page.lyric_labels[1].objectName() == "lyric_line_active"

    fake.positionChanged.emit(11000)
    assert page.active_lyric_index == 2
    assert page.lyric_labels[2].objectName() == "lyric_line_active"

    # 已用时间随位置刷新；自动滚动在歌词足够多时调整滚动条（有界）。
    assert page.elapsed_label.text() == "00:11"
    bar = page.scroll_area.verticalScrollBar()
    assert 0 <= bar.value() <= bar.maximum()


# ----------------------------------------------------------------------
# 传输按钮
# ----------------------------------------------------------------------
def test_transport_buttons_call_player(qt_app):
    fake = FakePlayer()
    page = NowPlayingPage(fake)

    page.play_button.click()
    page.next_button.click()
    page.previous_button.click()

    assert fake.calls == ["toggle_pause", "play_next", "play_previous"]


# ----------------------------------------------------------------------
# 进度 / 时长（不依赖 get_duration_ms）
# ----------------------------------------------------------------------
def test_duration_and_position_labels_and_seek_guard(qt_app, tmp_path):
    fake = FakePlayer()
    page = NowPlayingPage(fake)

    # FakePlayer 没有 get_duration_ms，时长完全来自信号。
    assert not hasattr(fake, "get_duration_ms")
    fake.durationChanged.emit(65000)
    assert page.total_label.text() == "01:05"
    assert page.progress_slider.maximum() == 65000

    fake.positionChanged.emit(5000)
    assert page.elapsed_label.text() == "00:05"
    assert page.progress_slider.value() == 5000

    # 程序性 setValue 不触发 seek；有了当前资源后用户滑动才跳转。
    fake.set_current(_resource(tmp_path))
    fake.durationChanged.emit(65000)  # 切歌后恢复滑块范围（资源未带时长）
    fake.calls.clear()
    page._on_position(8000)  # 程序性回写被 blockSignals 屏蔽
    assert ("seek", 8000) not in fake.calls

    page.progress_slider.setValue(30000)
    assert ("seek", 30000) in fake.calls


def test_state_and_error_reflect_in_page(qt_app):
    fake = FakePlayer()
    page = NowPlayingPage(fake)

    fake.stateChanged.emit(PlaybackState.PLAYING)
    assert page.play_button.text() == "❚❚"
    fake.stateChanged.emit(PlaybackState.PAUSED)
    assert page.play_button.text() == "▶"

    fake.errorOccurred.emit("解码失败")
    assert "解码失败" in page.status_label.text()


# ----------------------------------------------------------------------
# 无歌词 / 清空
# ----------------------------------------------------------------------
def test_no_lyrics_resource_shows_empty_message(qt_app, tmp_path):
    fake = FakePlayer()
    page = NowPlayingPage(fake)

    fake.set_current(_resource(tmp_path, with_lyrics=False))

    assert page.lyric_labels == []
    assert page.active_lyric_index == -1
    assert page.status_label.text() == NowPlayingPage.EMPTY_NO_LYRICS


def test_none_current_clears_page(qt_app, tmp_path):
    fake = FakePlayer()
    page = NowPlayingPage(fake)
    fake.set_current(_resource(tmp_path))
    assert page.lyric_labels

    fake.set_current(None)

    assert page.title_label.text() == "尚未播放"
    assert page.lyric_labels == []
    assert "尚未播放" in page.status_label.text()
