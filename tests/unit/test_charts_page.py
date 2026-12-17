"""排行榜页单元测试（全程 offscreen、无网络、无真实播放）。

覆盖：榜单渲染、播放按钮仅对可播放条目出现且调用播放器、无榜单来源时
的空状态、空结果处理与异常兜底。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.interfaces import PlaybackResource
from ui.pages.charts_page import ChartsPage


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


# ----------------------------------------------------------------------
# 假对象
# ----------------------------------------------------------------------
class FakeChartsProvider:
    """暴露 ``get_charts`` 的榜单提供方替身。"""

    display_name = "测试榜单"

    def __init__(self, items=None, error=None):
        self._items = items or []
        self._error = error
        self.calls = []

    def get_charts(self, limit=20):
        self.calls.append(limit)
        if self._error is not None:
            raise self._error
        return self._items


class FakePlayer:
    """记录 play_resource 调用而不触发任何真实播放的播放器替身。"""

    def __init__(self):
        self.calls = []

    def play_resource(self, resource):
        self.calls.append(resource)


class NoChartsProvider:
    """不提供榜单能力的普通提供方替身。"""

    display_name = "普通来源"

    def search(self, keyword):
        return []


def _playable_item(item_id="chart-1", title="热门曲目"):
    return AudioItem(
        id=item_id,
        title=title,
        artist="歌手甲",
        source=SourceType.JAMENDO,
        content_type=ContentType.MUSIC,
        playable_url="https://example.org/track.mp3",
        capabilities={Capability.PLAY},
    )


def _non_playable_item(item_id="chart-2", title="仅展示曲目"):
    # 无播放地址、无 PLAY 能力 -> can_play() 为 False
    return AudioItem(
        id=item_id,
        title=title,
        artist="歌手乙",
        source=SourceType.JAMENDO,
        content_type=ContentType.MUSIC,
        playable_url=None,
        official_url="https://example.org/track",
        capabilities={Capability.OFFICIAL_LINK},
    )


# ----------------------------------------------------------------------
# 用例
# ----------------------------------------------------------------------
def test_refresh_renders_rows(qt_app):
    provider = FakeChartsProvider([_playable_item(), _non_playable_item()])
    page = ChartsPage({SourceType.JAMENDO: provider}, FakePlayer())

    assert len(page.rows) == 2
    assert [row["rank"] for row in page.rows] == [1, 2]
    assert set(page.chart_items) == {"chart-1", "chart-2"}
    assert "已加载 2 首" in page.status_label.text()
    assert provider.calls == [20]


def test_play_button_only_for_playable_item(qt_app):
    player = FakePlayer()
    provider = FakeChartsProvider([_playable_item(), _non_playable_item()])
    page = ChartsPage({SourceType.JAMENDO: provider}, player)

    # 法律红线：仅可播放条目出现播放按钮。
    assert "chart-1" in page.play_buttons
    assert "chart-2" not in page.play_buttons

    page.play_buttons["chart-1"].click()

    assert len(player.calls) == 1
    played = player.calls[0]
    assert isinstance(played, PlaybackResource)
    assert played.url == "https://example.org/track.mp3"
    # 不可播放条目绝不进入播放器。
    assert all(call.url != "https://example.org/track" for call in player.calls)


def test_no_charts_provider_shows_empty_state(qt_app):
    page = ChartsPage({SourceType.LOCAL: NoChartsProvider()}, FakePlayer())

    assert page.rows == []
    assert "暂无榜单提供方" in page.status_label.text()


def test_empty_providers_safe_offscreen(qt_app):
    page = ChartsPage({}, FakePlayer())

    assert page.rows == []
    assert "暂无榜单提供方" in page.status_label.text()


def test_empty_result_handled(qt_app):
    provider = FakeChartsProvider([])
    page = ChartsPage({SourceType.JAMENDO: provider}, FakePlayer())

    assert page.rows == []
    assert "暂无数据" in page.status_label.text()


def test_provider_exception_handled(qt_app):
    provider = FakeChartsProvider(error=RuntimeError("boom"))
    page = ChartsPage({SourceType.JAMENDO: provider}, FakePlayer())

    assert page.rows == []
    assert "榜单加载失败" in page.status_label.text()
    assert "boom" in page.status_label.text()


def test_refresh_button_reloads(qt_app):
    provider = FakeChartsProvider([_playable_item()])
    page = ChartsPage({SourceType.JAMENDO: provider}, FakePlayer())

    page.refresh_btn.click()

    # 构造时调用一次，点击刷新再调用一次。
    assert provider.calls == [20, 20]
