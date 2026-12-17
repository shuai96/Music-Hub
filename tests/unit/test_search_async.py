"""搜索页异步化与日志的单元测试（offscreen，无网络、无真实播放）。

覆盖两类入口：

* :meth:`SearchPage.perform_search` 必须保持**同步**，供既有测试与主窗口
  直接调用并立即读取渲染结果（向后兼容）。
* :meth:`SearchPage.request_search` 是真正的 UI 入口：通过 QThread + Worker
  把跨提供方扇出检索移出 GUI 线程，结果经信号回到主线程渲染。

所有等待都用有界的 ``processEvents`` 循环，不使用 ``app.exec()`` 或长 sleep。
"""

import os
import time

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from ui.pages.search_page import SearchPage


# ----------------------------------------------------------------------
# 夹具 / 假对象
# ----------------------------------------------------------------------
@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


class _EmptyRegistry:
    """SearchPage 在非显式 providers 场景下只用到 registry.all()。"""

    def all(self):
        return []


class FakeSearchService:
    """可注入延迟/异常的搜索服务替身，记录每次调用参数。"""

    def __init__(self, grouped=None, *, delay=0.0, error=None):
        self._grouped = grouped if grouped is not None else {}
        self._delay = delay
        self._error = error
        self.calls = []

    @property
    def registry(self):
        return _EmptyRegistry()

    def search_grouped_sorted(self, keyword, limit=20):
        self.calls.append((keyword, limit))
        if self._delay:
            time.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return dict(self._grouped)


def _playable(item_id):
    return AudioItem(
        id=item_id,
        title=item_id,
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
        playable_url="https://example.org/track.mp3",
        capabilities={Capability.SEARCH, Capability.PLAY},
    )


def _link_only(item_id):
    return AudioItem(
        id=item_id,
        title=item_id,
        source=SourceType.NETEASE,
        content_type=ContentType.MUSIC,
        official_url="https://example.org/song",
        capabilities={Capability.SEARCH, Capability.OFFICIAL_LINK},
    )


def _grouped():
    """3 条结果：2 条可播放 + 1 条仅跳转。"""
    return {
        SourceType.LOCAL: [_playable("p1"), _playable("p2")],
        SourceType.NETEASE: [_link_only("n1")],
    }


def _pump_until(predicate, timeout=2.0):
    """在有界时间内处理事件循环，直到 predicate 成立；返回是否成功。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return predicate()


# ----------------------------------------------------------------------
# 同步入口：向后兼容
# ----------------------------------------------------------------------
def test_perform_search_is_synchronous_and_renders_immediately(qt_app):
    service = FakeSearchService(_grouped(), delay=0.1)
    page = SearchPage(service)

    started = time.monotonic()
    page.perform_search("关键词")
    elapsed = time.monotonic() - started

    # 调用返回时结果必须已经渲染（同步），且确实等待了服务完成。
    assert elapsed >= 0.09
    assert service.calls == [("关键词", 20)]
    assert set(page.result_items) == {"p1", "p2", "n1"}
    assert "找到 3 条结果" in page.status_label.text()
    assert "p1" in page.play_buttons and "p2" in page.play_buttons
    assert "n1" in page.official_buttons
    assert "n1" not in page.play_buttons


# ----------------------------------------------------------------------
# 异步入口：不阻塞 + 经信号渲染
# ----------------------------------------------------------------------
def test_request_search_does_not_block_and_renders_via_signal(qt_app):
    service = FakeSearchService(_grouped(), delay=0.3)
    page = SearchPage(service)

    started = time.monotonic()
    page.request_search("关键词")
    elapsed = time.monotonic() - started

    # 后台服务还在 sleep，主线程应立即返回且尚未渲染。
    assert elapsed < 0.2
    assert page.rows == []
    assert not page.search_button.isEnabled()
    assert "搜索中" in page.status_label.text()

    assert _pump_until(lambda: len(page.result_items) == 3)
    assert "找到 3 条结果" in page.status_label.text()
    assert page.search_button.isEnabled()
    assert page._search_thread is None


def test_request_search_ignores_second_request_while_running(qt_app):
    service = FakeSearchService(_grouped(), delay=0.25)
    page = SearchPage(service)

    page.request_search("first")
    page.request_search("second")

    # 工作线程可能尚未执行，先等第一次检索真正发起。
    assert _pump_until(lambda: bool(service.calls))
    # 运行中的守卫生效：第二次请求被忽略。
    assert service.calls == [("first", 20)]
    assert _pump_until(lambda: len(page.result_items) == 3)
    assert page.search_button.isEnabled()


def test_request_search_empty_keyword_reenables_button(qt_app):
    service = FakeSearchService(_grouped())
    page = SearchPage(service)
    page.search_button.setEnabled(False)

    page.request_search("   ")

    assert page.search_button.isEnabled()
    assert "请输入关键词" in page.status_label.text()
    assert service.calls == []


# ----------------------------------------------------------------------
# 异步入口：错误信号
# ----------------------------------------------------------------------
def test_request_search_error_shows_text_and_reenables_button(qt_app):
    service = FakeSearchService(_grouped(), delay=0.05, error=RuntimeError("boom"))
    page = SearchPage(service)

    page.request_search("出错")

    assert not page.search_button.isEnabled()
    assert _pump_until(lambda: "搜索失败" in page.status_label.text())
    assert "boom" in page.status_label.text()
    assert page.search_button.isEnabled()
    assert page._search_thread is None
    assert page.rows == []
