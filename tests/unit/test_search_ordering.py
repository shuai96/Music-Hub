"""“可播放优先”排序单元测试。

核心部分完全框架无关（假提供方、无网络、无 Qt）；UI 部分使用 offscreen
QApplication，验证搜索页按 ``search_grouped_sorted`` 的返回顺序渲染。
排序只重排展示顺序，不改变任何条目的可播放性。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.services.search_service import ProviderRegistry, SearchService


# ----------------------------------------------------------------------
# 假对象（框架无关）
# ----------------------------------------------------------------------
class FakeProvider:
    """最小可用提供方替身，仅实现聚合器需要的接口。"""

    def __init__(self, source, capabilities, results):
        self._source = source
        self._caps = set(capabilities)
        self._results = list(results)
        self.calls = []

    @property
    def provider_id(self):
        return self._source

    @property
    def display_name(self):
        return f"fake-{self._source.value}"

    def is_available(self):
        return True

    def get_capabilities(self):
        return set(self._caps)

    def search(self, keyword, limit=20):
        self.calls.append((keyword, limit))
        return list(self._results)


def _item(item_id, source, *, playable=False, official=False):
    """构造条目：可播放需同时有播放地址与 PLAY 能力；仅跳转有官方链接。"""
    caps = {Capability.SEARCH}
    if playable:
        caps.add(Capability.PLAY)
    if official:
        caps.add(Capability.OFFICIAL_LINK)
    return AudioItem(
        id=item_id,
        title=item_id,
        source=source,
        content_type=ContentType.MUSIC,
        playable_url="https://example.org/track.mp3" if playable else None,
        official_url="https://example.org/song" if official else None,
        capabilities=caps,
    )


def _service_with_all_sources():
    """注册顺序刻意让“仅跳转”来源排在最前，以验证重排效果。"""

    netease = FakeProvider(  # 仅跳转来源
        SourceType.NETEASE,
        {Capability.SEARCH, Capability.OFFICIAL_LINK},
        [
            _item("n1", SourceType.NETEASE, official=True),
            _item("n2", SourceType.NETEASE, official=True),
        ],
    )
    local = FakeProvider(  # 纯可播放来源
        SourceType.LOCAL,
        {Capability.SEARCH, Capability.PLAY},
        [
            _item("l1", SourceType.LOCAL, playable=True),
            _item("l2", SourceType.LOCAL, playable=True),
        ],
    )
    jamendo = FakeProvider(  # 混合来源：条目顺序刻意交错
        SourceType.JAMENDO,
        {Capability.SEARCH, Capability.PLAY, Capability.OFFICIAL_LINK},
        [
            _item("j_link1", SourceType.JAMENDO, official=True),
            _item("j_play1", SourceType.JAMENDO, playable=True),
            _item("j_link2", SourceType.JAMENDO, official=True),
            _item("j_play2", SourceType.JAMENDO, playable=True),
        ],
    )

    registry = ProviderRegistry()
    for provider in (netease, local, jamendo):
        registry.register(provider)
    return SearchService(registry)


# ----------------------------------------------------------------------
# 核心：分组排序
# ----------------------------------------------------------------------
def test_search_grouped_sorted_puts_playable_sources_first():
    service = _service_with_all_sources()

    grouped = service.search_grouped_sorted("关键词")

    # 含可播放条目的来源优先，且两类来源内部保持注册时的相对顺序（稳定）。
    assert list(grouped) == [SourceType.LOCAL, SourceType.JAMENDO, SourceType.NETEASE]


def test_search_grouped_sorted_sorts_items_within_each_group():
    service = _service_with_all_sources()

    grouped = service.search_grouped_sorted("关键词")

    # 混合来源内：可播放条目先出现，各层内部保持相对顺序（稳定）。
    assert [i.id for i in grouped[SourceType.JAMENDO]] == [
        "j_play1",
        "j_play2",
        "j_link1",
        "j_link2",
    ]
    # 纯可播放 / 纯跳转来源顺序不变。
    assert [i.id for i in grouped[SourceType.LOCAL]] == ["l1", "l2"]
    assert [i.id for i in grouped[SourceType.NETEASE]] == ["n1", "n2"]


def test_search_grouped_sorted_is_new_dict_and_does_not_mutate_search():
    service = _service_with_all_sources()

    raw = service.search("关键词")
    raw_order = {source: [i.id for i in items] for source, items in raw.items()}
    grouped = service.search_grouped_sorted("关键词")

    assert grouped is not raw
    # 原 search() 结果保持原始顺序（仅跳转在前、混合条目交错）。
    assert list(raw) == [SourceType.NETEASE, SourceType.LOCAL, SourceType.JAMENDO]
    assert {source: [i.id for i in items] for source, items in raw.items()} == raw_order
    assert [i.id for i in raw[SourceType.JAMENDO]] == [
        "j_link1",
        "j_play1",
        "j_link2",
        "j_play2",
    ]


# ----------------------------------------------------------------------
# 核心：扁平排序
# ----------------------------------------------------------------------
def test_search_sorted_puts_all_playable_items_before_link_only():
    service = _service_with_all_sources()

    results = service.search_sorted("关键词")

    # 全局稳定排序：可播放条目在前，各自层级内保持原始相对顺序。
    assert [i.id for i in results] == [
        "l1",
        "l2",
        "j_play1",
        "j_play2",
        "n1",
        "n2",
        "j_link1",
        "j_link2",
    ]
    assert all(i.can_play() for i in results[:4])
    assert all(not i.can_play() for i in results[4:])


# ----------------------------------------------------------------------
# UI：按可播放优先顺序渲染
# ----------------------------------------------------------------------
@pytest.fixture(scope="module")
def qt_app():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


class StubSearchService:
    """返回刻意未排序的分组；search_grouped_sorted 返回已排序分组。"""

    def __init__(self):
        self.called = None
        self.unsorted = {
            SourceType.NETEASE: [_item("n1", SourceType.NETEASE, official=True)],
            SourceType.LOCAL: [
                _item("l1", SourceType.LOCAL, playable=True),
                _item("l2", SourceType.LOCAL, playable=True),
            ],
        }
        self.sorted = {
            SourceType.LOCAL: [
                _item("l1", SourceType.LOCAL, playable=True),
                _item("l2", SourceType.LOCAL, playable=True),
            ],
            SourceType.NETEASE: [_item("n1", SourceType.NETEASE, official=True)],
        }

    @property
    def registry(self):
        class _Registry:
            @staticmethod
            def all():
                return []

        return _Registry()

    def search(self, keyword, limit=20):
        self.called = "search"
        return self.unsorted

    def search_grouped_sorted(self, keyword, limit=20):
        self.called = "search_grouped_sorted"
        return self.sorted


class StubProvider:
    display_name = "本地音乐"

    def __init__(self, source):
        self.provider_id = source


class StubPlayer:
    def __init__(self):
        self.calls = []

    def play_resource(self, resource):
        self.calls.append(resource)


def test_search_page_renders_playable_source_and_items_first(qt_app):
    from ui.pages.search_page import SearchPage

    service = StubSearchService()
    providers = {
        SourceType.LOCAL: StubProvider(SourceType.LOCAL),
        SourceType.NETEASE: StubProvider(SourceType.NETEASE),
    }
    page = SearchPage(service, StubPlayer(), providers)

    page.perform_search("x")

    # 使用了排序入口，而非旧的 search()。
    assert service.called == "search_grouped_sorted"
    # 结果行顺序：可播放来源的条目在前，仅跳转条目在后。
    assert [row["item"].id for row in page.rows] == ["l1", "l2", "n1"]
    assert [page.badges[row["item"].id] for row in page.rows] == [
        "可播放",
        "可播放",
        "仅跳转",
    ]
    # 来源标题顺序同样以可播放来源开头。
    headers = [
        page.results_layout.itemAt(i).widget().text()
        for i in range(page.results_layout.count())
        if page.results_layout.itemAt(i).widget() is not None
        and page.results_layout.itemAt(i).widget().objectName() == "section_title"
    ]
    assert headers and "本地音乐" in headers[0]
