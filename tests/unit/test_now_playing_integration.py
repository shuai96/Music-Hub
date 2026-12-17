"""「正在播放」页面接入的 UI 集成测试（全程 offscreen、无网络、无真实播放）。

覆盖：PlayerBar 的展开信号、MainWindow 页面注册与跳转、侧边栏入口，
以及 NowPlayingPage 可用假播放器构造。遵循 test_ui_integration.py 的夹具约定。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine

from app.config import AppConfig
from app.lifecycle import ApplicationLifecycle
from core.domain.enums import PlaybackState
from infrastructure.database import Database
from ui.components.player_bar import PlayerBar
from ui.main_window import MainWindow


# ----------------------------------------------------------------------
# 公共夹具 / 假对象（沿用 test_ui_integration.py 的模式）
# ----------------------------------------------------------------------
@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def config(tmp_path):
    return AppConfig(
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        log_level="ERROR",
    )


@pytest.fixture
def memory_db():
    """内存 SQLite 引擎，装配过程完全不触碰真实数据库文件。"""
    return Database(engine=create_engine("sqlite://"))


@pytest.fixture
def context(qt_app, config, memory_db):
    lifecycle = ApplicationLifecycle(config, database=memory_db)
    ctx = lifecycle.startup()
    yield ctx
    lifecycle.shutdown()


class FakePlayer(QObject):
    """记录调用而不触发任何真实播放的播放器替身。"""

    positionChanged = Signal(int)
    durationChanged = Signal(int)
    stateChanged = Signal(object)
    errorOccurred = Signal(str)
    queueChanged = Signal()
    currentChanged = Signal(object)

    def __init__(self):
        super().__init__()
        self.calls = []
        self.current = None
        self.volume = None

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
        self.volume = volume

    def get_state(self):
        return PlaybackState.STOPPED

    def get_position_ms(self):
        return 0


# ----------------------------------------------------------------------
# PlayerBar 展开信号
# ----------------------------------------------------------------------
def test_player_bar_emits_open_now_playing(qt_app):
    bar = PlayerBar(FakePlayer())

    seen = []
    bar.open_now_playing.connect(lambda: seen.append(True))
    bar.now_playing_btn.click()

    assert seen == [True]


def test_clicking_player_bar_control_switches_page(qt_app, context):
    window = MainWindow(context)
    assert window.pages.currentIndex() == window.page_index["home"]

    seen = []
    window.player_bar.open_now_playing.connect(lambda: seen.append(True))

    window.player_bar.now_playing_btn.click()

    assert seen == [True]
    assert window.pages.currentIndex() == window.page_index["now_playing"]
    assert window.sidebar.buttons["now_playing"].property("active") is True


# ----------------------------------------------------------------------
# 页面注册
# ----------------------------------------------------------------------
def test_now_playing_registered_in_page_index(qt_app, context):
    window = MainWindow(context)

    assert "now_playing" in window.page_index
    index = window.page_index["now_playing"]
    assert window.pages.widget(index).title == "正在播放"


# ----------------------------------------------------------------------
# 侧边栏入口
# ----------------------------------------------------------------------
def test_sidebar_has_now_playing_entry(qt_app, context):
    window = MainWindow(context)
    sidebar = window.sidebar

    assert "now_playing" in sidebar.buttons
    assert "正在播放" in sidebar.buttons["now_playing"].text()

    seen = []
    sidebar.page_changed.connect(seen.append)
    sidebar.buttons["now_playing"].click()

    assert seen == ["now_playing"]


# ----------------------------------------------------------------------
# NowPlayingPage 可构造（并行 worker 文件未就绪时优雅跳过）
# ----------------------------------------------------------------------
def test_now_playing_page_constructs_with_fake_player(qt_app):
    module = pytest.importorskip(
        "ui.pages.now_playing_page",
        reason="并行 worker 的 now_playing_page.py 尚未就绪",
    )
    page = module.NowPlayingPage(FakePlayer())

    assert page.player is not None
    assert page.title == "正在播放"
