"""阶段 10 UI 集成测试（全程 offscreen、无网络、无真实播放）。

覆盖：上下文装配、bootstrap 注入、主窗口构造、播放条控件与信号、
搜索结果的可播放/仅跳转操作门控。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine

from app.bootstrap import bootstrap
from app.config import AppConfig
from app.lifecycle import AppContext, ApplicationLifecycle
from core.domain.enums import Capability, ContentType, PlaybackState, SourceType
from core.domain.models.audio_item import AudioItem
from core.interfaces import PlaybackResource
from core.services.search_service import SearchService
from infrastructure.database import Database
from providers.base import BaseProvider
from ui.components.player_bar import PlayerBar
from ui.main_window import MainWindow
from ui.pages.search_page import SearchPage


# ----------------------------------------------------------------------
# 公共夹具 / 假对象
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

    def play_resource(self, resource):
        self.calls.append(("play_resource", resource))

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


class StubProvider(BaseProvider):
    """返回固定结果的提供方替身，可记录官方跳转调用。"""

    def __init__(self, source, results, capabilities):
        self._source = source
        self._results = list(results)
        self._caps = set(capabilities)
        self.opened = []

    @property
    def provider_id(self):
        return self._source

    @property
    def display_name(self):
        return f"stub-{self._source.value}"

    def get_capabilities(self):
        return set(self._caps)

    def search(self, keyword, limit=20):
        return list(self._results)

    def get_detail(self, item_id):
        return None

    def open_official(self, url):
        self.opened.append(url)
        return True


def _playable_item(item_id="L1", source=SourceType.LOCAL):
    return AudioItem(
        id=item_id,
        title="本地曲目",
        source=source,
        content_type=ContentType.MUSIC,
        playable_url="file:///tmp/music.mp3",
        capabilities={Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY},
    )


def _link_item(item_id="N1", source=SourceType.NETEASE):
    return AudioItem(
        id=item_id,
        title="在线曲目",
        source=source,
        content_type=ContentType.MUSIC,
        official_url="https://example.invalid/song/1",
        capabilities={Capability.SEARCH, Capability.GET_DETAIL, Capability.OFFICIAL_LINK},
    )


# ----------------------------------------------------------------------
# 装配 / 主窗口
# ----------------------------------------------------------------------
def test_context_builds_offscreen_with_all_services(context):
    assert isinstance(context, AppContext)
    assert context.database is not None
    assert context.search_service is not None
    assert context.player is not None
    assert context.favorite_service is not None
    assert context.history_service is not None
    assert context.subscription_service is not None
    assert context.local_library_service is not None
    assert context.local_provider.library is context.local_library_service
    assert len(context.search_service.registry.all()) == 7
    assert set(context.providers) == {
        SourceType.LOCAL,
        SourceType.NETEASE,
        SourceType.QQ_MUSIC,
        SourceType.JAMENDO,
        SourceType.LIBRIVOX,
        SourceType.INTERNET_ARCHIVE,
        SourceType.WIKIMEDIA,
    }


def test_bootstrap_injects_context_into_main_window(qt_app, config, memory_db):
    app, window = bootstrap(database=memory_db, config=config)

    assert app is QApplication.instance()
    assert isinstance(window, MainWindow)
    assert type(window).__name__ == "MainWindow"
    assert window.player is window.context.player
    assert isinstance(window.search_page, SearchPage)
    assert "search" in window.page_index


def test_main_window_constructs_with_context(context):
    window = MainWindow(context)

    assert window.context is context
    assert "home" in window.page_index
    assert "music" in window.page_index
    assert "search" in window.page_index
    assert isinstance(window.player_bar, PlayerBar)

    calls = []
    window.search_page.perform_search = lambda keyword: calls.append(keyword)
    window.show_search_results("  关键词  ")
    assert calls == ["  关键词  "]
    assert window.pages.currentIndex() == window.page_index["search"]


# ----------------------------------------------------------------------
# 播放条
# ----------------------------------------------------------------------
def test_player_bar_controls_enabled_and_clicks_call_manager(qt_app):
    fake = FakePlayer()
    bar = PlayerBar(fake)

    for control in (
        bar.play_btn,
        bar.previous_btn,
        bar.next_btn,
        bar.progress,
        bar.volume,
    ):
        assert control.isEnabled()

    bar.play_btn.click()
    bar.previous_btn.click()
    bar.next_btn.click()
    # 构造时会用滑块初值初始化一次音量，故只断言末尾三次点击调用。
    assert fake.calls[-3:] == ["toggle_pause", "play_previous", "play_next"]

    bar.volume.setValue(30)
    assert ("volume", pytest.approx(0.3)) in fake.calls


def test_player_bar_reflects_player_signals_and_guards_seek(qt_app):
    fake = FakePlayer()
    bar = PlayerBar(fake)

    fake.stateChanged.emit(PlaybackState.PLAYING)
    assert bar.play_btn.text() == "❚❚"
    fake.stateChanged.emit(PlaybackState.PAUSED)
    assert bar.play_btn.text() == "▶"

    resource = PlaybackResource(
        url="file:///tmp/music.mp3",
        title="测试曲目",
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
    )
    fake.currentChanged.emit(resource)
    assert bar.title.text() == "测试曲目"
    assert bar.subtitle.text() == SourceType.LOCAL.value

    fake.durationChanged.emit(60000)
    assert bar.progress.maximum() == 60000
    fake.positionChanged.emit(10000)
    assert bar.progress.value() == 10000

    # 程序性 setValue（模拟位置回写）不应触发 seek。
    bar.progress.setValue(20000)
    assert ("seek", 20000) not in fake.calls

    # 有当前资源时，用户滑动才触发 seek。
    fake.current = resource
    bar.progress.setValue(30000)
    assert ("seek", 30000) in fake.calls

    fake.errorOccurred.emit("测试错误")
    assert "测试错误" in bar.subtitle.text()


# ----------------------------------------------------------------------
# 搜索页：能力门控
# ----------------------------------------------------------------------
def _search_page_with(*providers, player=None):
    service = SearchService()
    for provider in providers:
        service.register(provider)
    mapping = {provider.provider_id: provider for provider in service.registry.all()}
    return SearchPage(service, player, mapping)


def test_search_page_renders_and_gates_playable_vs_link_only(qt_app):
    local = StubProvider(
        SourceType.LOCAL,
        [_playable_item()],
        {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY},
    )
    netease = StubProvider(
        SourceType.NETEASE,
        [_link_item()],
        {Capability.SEARCH, Capability.GET_DETAIL, Capability.OFFICIAL_LINK},
    )
    player = FakePlayer()
    page = _search_page_with(local, netease, player=player)

    page.perform_search("关键词")

    assert set(page.result_items) == {"L1", "N1"}
    assert page.badges["L1"] == "可播放"
    assert page.badges["N1"] == "仅跳转"
    # 法律红线：仅可播放条目出现播放按钮，仅链接条目出现跳转按钮。
    assert "L1" in page.play_buttons and "N1" not in page.play_buttons
    assert "N1" in page.official_buttons and "L1" not in page.official_buttons

    page.play_buttons["L1"].click()
    played = [call for call in player.calls if call[0] == "play_resource"]
    assert len(played) == 1
    assert played[0][1].url == "file:///tmp/music.mp3"
    assert isinstance(played[0][1], PlaybackResource)

    page.official_buttons["N1"].click()
    assert netease.opened == ["https://example.invalid/song/1"]
    # 跳转条目绝不进入播放器。
    assert len(played) == 1


def test_search_page_empty_and_error_states(qt_app, monkeypatch):
    empty = StubProvider(SourceType.LOCAL, [], {Capability.SEARCH})
    page = _search_page_with(empty)
    page.perform_search("无结果")
    assert "没有找到" in page.status_label.text()

    def explode(keyword, limit=20):
        raise RuntimeError("boom")

    monkeypatch.setattr(page.search_service, "search", explode)
    page.perform_search("出错")
    assert "搜索失败" in page.status_label.text()
