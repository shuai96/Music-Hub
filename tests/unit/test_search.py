"""统一搜索服务单元测试（全部使用假提供方，无网络、无 Qt）。"""

import logging

import pytest

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.errors import NetworkError, ParseError, ProviderError
from core.services.search_service import (
    ProviderRegistry,
    SearchAggregator,
    SearchService,
)
from providers.base import BaseProvider


class FakeProvider(BaseProvider):
    """可配置能力/结果/错误/可用性的假提供方。"""

    def __init__(
        self,
        source: SourceType,
        capabilities,
        results=None,
        error=None,
        available: bool = True,
    ):
        self._source = source
        self._caps = set(capabilities)
        self._results = list(results or [])
        self._error = error
        self._available = available
        self.calls: list[tuple[str, int]] = []

    @property
    def provider_id(self) -> SourceType:
        return self._source

    @property
    def display_name(self) -> str:
        return f"fake-{self._source.value}"

    def get_capabilities(self) -> set[Capability]:
        return set(self._caps)

    def is_available(self) -> bool:
        return self._available

    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        self.calls.append((keyword, limit))
        if self._error is not None:
            raise self._error
        return list(self._results)

    def get_detail(self, item_id: str) -> AudioItem | None:
        return None


def _make_local_provider(results=None, **kwargs):
    """本地类提供方：SEARCH + PLAY，返回可直接播放的条目。"""
    return FakeProvider(
        SourceType.LOCAL,
        {Capability.SEARCH, Capability.PLAY},
        results=[
            _item("local-1", SourceType.LOCAL, playable=True),
            _item("local-2", SourceType.LOCAL, playable=True),
        ]
        if results is None
        else results,
        **kwargs,
    )


def _make_link_provider(results=None, **kwargs):
    """网易云类提供方：SEARCH + OFFICIAL_LINK，无 PLAY。"""
    return FakeProvider(
        SourceType.NETEASE,
        {Capability.SEARCH, Capability.OFFICIAL_LINK},
        results=[
            _item("netease-1", SourceType.NETEASE, official=True),
        ]
        if results is None
        else results,
        **kwargs,
    )


def _item(item_id, source, *, playable=False, official=False):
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
        playable_url="file:///tmp/music.mp3" if playable else None,
        official_url="https://example.com/song" if official else None,
        capabilities=caps,
    )


def _registry_with(*providers):
    registry = ProviderRegistry()
    for provider in providers:
        registry.register(provider)
    return registry


# ----------------------------------------------------------------------
# 分组 / 扁平化搜索
# ----------------------------------------------------------------------
def test_grouped_search_groups_by_source_and_forwards_limit():
    local = _make_local_provider()
    link = _make_link_provider()
    aggregator = SearchAggregator(_registry_with(local, link))

    grouped = aggregator.search("关键词", 7)

    assert set(grouped) == {SourceType.LOCAL, SourceType.NETEASE}
    assert [i.id for i in grouped[SourceType.LOCAL]] == ["local-1", "local-2"]
    assert [i.id for i in grouped[SourceType.NETEASE]] == ["netease-1"]
    assert local.calls == [("关键词", 7)]
    assert link.calls == [("关键词", 7)]


def test_search_flat_returns_single_combined_list():
    local = _make_local_provider()
    link = _make_link_provider()
    aggregator = SearchAggregator(_registry_with(local, link))

    flat = aggregator.search_flat("关键词")

    assert [i.id for i in flat] == ["local-1", "local-2", "netease-1"]


def test_non_search_provider_is_skipped():
    detail_only = FakeProvider(SourceType.PODCAST_RSS, {Capability.GET_DETAIL}, [_item("x", SourceType.PODCAST_RSS)])
    aggregator = SearchAggregator(_registry_with(detail_only))

    assert aggregator.search("关键词") == {}
    assert detail_only.calls == []


def test_search_legacy_limit_keyword_is_backward_compatible():
    local = _make_local_provider()
    aggregator = SearchAggregator(_registry_with(local))

    aggregator.search("旧参数", limit=3)
    assert local.calls[-1] == ("旧参数", 3)

    aggregator.search("新参数", 5)
    assert local.calls[-1] == ("新参数", 5)


# ----------------------------------------------------------------------
# 能力过滤
# ----------------------------------------------------------------------
def test_search_capable_play_excludes_link_only_provider():
    local = _make_local_provider()
    link = _make_link_provider()
    aggregator = SearchAggregator(_registry_with(local, link))

    results = aggregator.search_capable("关键词", {Capability.PLAY})

    assert [i.id for i in results] == ["local-1", "local-2"]
    assert all(i.can_play() for i in results)
    # 链接型提供方完全没被调用，杜绝伪造可播放内容。
    assert link.calls == []


def test_search_capable_official_link_includes_link_only_provider():
    local = _make_local_provider()
    link = _make_link_provider()
    aggregator = SearchAggregator(_registry_with(local, link))

    results = aggregator.search_capable("关键词", {Capability.OFFICIAL_LINK})

    assert [i.id for i in results] == ["netease-1"]
    assert all(i.needs_official_link() for i in results)
    assert local.calls == []


def test_search_capable_requires_all_capabilities():
    # 仅声明 PLAY 的提供方不能满足 {PLAY, OFFICIAL_LINK}。
    local = _make_local_provider()
    aggregator = SearchAggregator(_registry_with(local))

    assert aggregator.search_capable("关键词", {Capability.PLAY, Capability.OFFICIAL_LINK}) == []
    assert local.calls == []


# ----------------------------------------------------------------------
# 故障隔离 / 可用性
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "error",
    [ProviderError("boom"), NetworkError("offline"), ParseError("bad json")],
)
def test_provider_failure_is_isolated_and_logged(error, caplog):
    failing = _make_local_provider(error=error)  # 与本地提供方同来源，单独注册
    good = _make_link_provider()
    registry = ProviderRegistry()
    registry.register(failing)  # LOCAL
    registry.register(good)  # NETEASE
    aggregator = SearchAggregator(registry)

    with caplog.at_level(logging.WARNING, logger="core.services.search_service"):
        grouped = aggregator.search("关键词")

    assert set(grouped) == {SourceType.NETEASE}
    assert [i.id for i in grouped[SourceType.NETEASE]] == ["netease-1"]
    assert "检索失败" in caplog.text


def test_unavailable_provider_is_skipped():
    unavailable = _make_local_provider(available=False)
    aggregator = SearchAggregator(_registry_with(unavailable))

    assert aggregator.search("关键词") == {}
    assert unavailable.calls == []


# ----------------------------------------------------------------------
# 去重
# ----------------------------------------------------------------------
def test_dedupe_by_id_within_source_keeps_first_occurrence():
    provider = _make_local_provider(
        results=[
            _item("dup", SourceType.LOCAL),
            _item("other", SourceType.LOCAL),
            _item("dup", SourceType.LOCAL),
        ]
    )
    aggregator = SearchAggregator(_registry_with(provider))

    grouped = aggregator.search("关键词")

    assert [i.id for i in grouped[SourceType.LOCAL]] == ["dup", "other"]


def test_dedupe_is_per_source_not_global():
    local = _make_local_provider(results=[_item("same", SourceType.LOCAL, playable=True)])
    link = _make_link_provider(results=[_item("same", SourceType.NETEASE, official=True)])
    aggregator = SearchAggregator(_registry_with(local, link))

    flat = aggregator.search_flat("关键词")

    # 不同来源的同 id 条目都保留。
    assert [i.id for i in flat] == ["same", "same"]


# ----------------------------------------------------------------------
# providers_with
# ----------------------------------------------------------------------
def test_providers_with_filters_by_capability():
    local = _make_local_provider()
    link = _make_link_provider()
    detail_only = FakeProvider(SourceType.PODCAST_RSS, {Capability.GET_DETAIL})
    aggregator = SearchAggregator(_registry_with(local, link, detail_only))

    assert aggregator.providers_with(Capability.PLAY) == [local]
    assert aggregator.providers_with(Capability.OFFICIAL_LINK) == [link]
    assert aggregator.providers_with(Capability.SEARCH) == [local, link]
    assert aggregator.providers_with(Capability.DOWNLOAD) == []


def test_providers_with_ignores_availability():
    unavailable = _make_local_provider(available=False)
    aggregator = SearchAggregator(_registry_with(unavailable))

    assert aggregator.providers_with(Capability.PLAY) == [unavailable]


# ----------------------------------------------------------------------
# 门面 SearchService
# ----------------------------------------------------------------------
def test_facade_creates_empty_registry_and_registers():
    service = SearchService()
    service.register(_make_local_provider())
    service.register(_make_link_provider())

    assert len(service.registry.all()) == 2
    assert set(service.search("关键词")) == {SourceType.LOCAL, SourceType.NETEASE}
    assert [i.id for i in service.search_flat("关键词")] == [
        "local-1",
        "local-2",
        "netease-1",
    ]


def test_facade_playable_results_and_capability_helpers():
    service = SearchService()
    service.register(_make_local_provider())
    service.register(_make_link_provider())

    assert [i.id for i in service.playable_results("关键词")] == ["local-1", "local-2"]
    assert [i.id for i in service.search_capable("关键词", {Capability.OFFICIAL_LINK})] == [
        "netease-1"
    ]
    assert len(service.providers_with(Capability.PLAY)) == 1


def test_facade_accepts_injected_registry():
    registry = _registry_with(_make_link_provider())
    service = SearchService(registry)

    assert service.registry is registry
    assert [i.id for i in service.search_flat("关键词")] == ["netease-1"]


# ----------------------------------------------------------------------
# 注册表向后兼容
# ----------------------------------------------------------------------
def test_registry_operations_backward_compatible():
    registry = ProviderRegistry()
    provider = _make_link_provider()

    assert registry.get(SourceType.NETEASE) is None
    registry.register(provider)
    assert registry.get(SourceType.NETEASE) is provider
    assert registry.all() == [provider]

    with pytest.raises(ProviderError):
        registry.register(_make_link_provider())

    registry.unregister(SourceType.NETEASE)
    assert registry.get(SourceType.NETEASE) is None
    assert registry.all() == []
