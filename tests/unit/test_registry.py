"""提供方注册表与聚合搜索单元测试。"""

import pytest

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.errors import ProviderError
from core.services.search_service import ProviderRegistry, SearchAggregator
from providers.base import BaseProvider


class FakeProvider(BaseProvider):
    """用于测试的假提供方。"""

    def __init__(self, source, capabilities, results=None, error=None):
        self._source = source
        self._caps = capabilities
        self._results = results or []
        self._error = error

    @property
    def provider_id(self) -> SourceType:
        return self._source

    @property
    def display_name(self) -> str:
        return f"fake-{self._source.value}"

    def get_capabilities(self) -> set[Capability]:
        return self._caps

    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        if self._error is not None:
            raise self._error
        return list(self._results)

    def get_detail(self, item_id: str) -> AudioItem | None:
        return None


def _item(source, name):
    return AudioItem(
        id=name,
        title=name,
        source=source,
        content_type=ContentType.MUSIC,
        capabilities={Capability.SEARCH},
    )


def test_register_get_all_and_unregister():
    registry = ProviderRegistry()
    provider = FakeProvider(SourceType.NETEASE, {Capability.SEARCH})
    registry.register(provider)

    assert registry.get(SourceType.NETEASE) is provider
    assert registry.all() == [provider]
    assert registry.get(SourceType.QQ_MUSIC) is None

    registry.unregister(SourceType.NETEASE)
    assert registry.get(SourceType.NETEASE) is None
    assert registry.all() == []


def test_duplicate_registration_raises():
    registry = ProviderRegistry()
    registry.register(FakeProvider(SourceType.NETEASE, {Capability.SEARCH}))

    with pytest.raises(ProviderError):
        registry.register(FakeProvider(SourceType.NETEASE, {Capability.SEARCH}))


def test_aggregator_fans_out_and_groups_by_source():
    registry = ProviderRegistry()
    netease_item = _item(SourceType.NETEASE, "a")
    qq_item = _item(SourceType.QQ_MUSIC, "b")

    registry.register(
        FakeProvider(SourceType.NETEASE, {Capability.SEARCH}, [netease_item])
    )
    registry.register(
        FakeProvider(SourceType.QQ_MUSIC, {Capability.SEARCH}, [qq_item])
    )
    # 未声明 SEARCH 能力的提供方应被跳过
    registry.register(
        FakeProvider(SourceType.PODCAST_RSS, {Capability.GET_DETAIL}, [_item(SourceType.PODCAST_RSS, "c")])
    )
    # 搜索抛错的提供方应被跳过，不影响其它结果
    registry.register(
        FakeProvider(
            SourceType.AUDIOBOOK_SOURCE,
            {Capability.SEARCH},
            error=ProviderError("boom"),
        )
    )

    aggregator = SearchAggregator(registry)
    results = aggregator.search("关键词", limit=5)

    assert set(results) == {SourceType.NETEASE, SourceType.QQ_MUSIC}
    assert results[SourceType.NETEASE] == [netease_item]
    assert results[SourceType.QQ_MUSIC] == [qq_item]
