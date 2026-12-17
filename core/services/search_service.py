"""提供方注册与统一搜索服务。

本模块属于核心层，保持框架无关：不依赖 PySide6、SQLAlchemy 或任何网络库，
仅使用标准库 ``logging`` 记录单个提供方的检索失败。

对上层（UI）提供统一入口：

* :class:`ProviderRegistry`：按来源管理提供方实例。
* :class:`SearchAggregator`：跨提供方扇出检索、按来源分组/扁平化、按能力过滤。
* :class:`SearchService`：持有注册表与聚合器的门面，提供单一调用入口。
"""

import logging

from core.domain.enums import Capability, SourceType
from core.domain.models.audio_item import AudioItem
from core.errors import NetworkError, ParseError, ProviderError
from core.interfaces.provider import Provider

logger = logging.getLogger(__name__)

__all__ = ["ProviderRegistry", "SearchAggregator", "SearchService"]

# 单个提供方检索失败时统一捕获的业务异常类型。
_PROVIDER_FAILURE_ERRORS = (ProviderError, NetworkError, ParseError)


class ProviderRegistry:
    """提供方注册表：按来源类型管理唯一实例。"""

    def __init__(self):
        self._providers: dict[SourceType, Provider] = {}

    def register(self, provider: Provider) -> None:
        """注册提供方；同一来源重复注册时抛出 ProviderError。"""
        source = provider.provider_id
        if source in self._providers:
            raise ProviderError(f"提供方已注册: {source}")
        self._providers[source] = provider

    def get(self, source_type: SourceType) -> Provider | None:
        """按来源获取提供方，未注册时返回 None。"""
        return self._providers.get(source_type)

    def all(self) -> list[Provider]:
        """返回全部已注册提供方。"""
        return list(self._providers.values())

    def unregister(self, source_type: SourceType) -> None:
        """注销指定来源的提供方（不存在时静默忽略）。"""
        self._providers.pop(source_type, None)


class SearchAggregator:
    """跨提供方聚合搜索：扇出请求并按来源分组汇总结果。

    设计要点：

    * 只让可用（``is_available()``）且声明 ``SEARCH`` 能力的提供方参与。
    * 单个提供方失败时跳过并记录日志，不影响其它提供方（故障隔离）。
    * 同一来源内按条目 ``id`` 去重，保留首次出现的结果。
    """

    def __init__(self, registry: ProviderRegistry):
        self._registry = registry

    @staticmethod
    def _resolve_limit(limit_per_source: int, limit: int | None) -> int:
        """兼容旧的关键字参数 ``limit``；显式传入时优先采用。"""
        return limit if limit is not None else limit_per_source

    @staticmethod
    def _dedupe(items: list[AudioItem]) -> list[AudioItem]:
        """按条目 id 去重（同一来源内），保留首次出现的顺序。"""
        seen: set[str] = set()
        unique: list[AudioItem] = []
        for item in items:
            if item.id in seen:
                continue
            seen.add(item.id)
            unique.append(item)
        return unique

    def _collect(
        self,
        keyword: str,
        limit_per_source: int,
        required: set[Capability],
    ) -> dict[SourceType, list[AudioItem]]:
        """扇出检索的内部实现。

        只有可用、支持 ``SEARCH`` 且声明全部 ``required`` 能力的提供方参与。
        逐提供方隔离业务异常并记录日志。
        """
        results: dict[SourceType, list[AudioItem]] = {}
        for provider in self._registry.all():
            source = provider.provider_id

            if not provider.is_available():
                logger.debug("提供方 %s 不可用，跳过检索", source)
                continue

            caps = provider.get_capabilities()
            # SEARCH 是执行检索的前提；required 由调用方额外指定。
            if Capability.SEARCH not in caps or not required.issubset(caps):
                continue

            try:
                items = provider.search(keyword, limit_per_source)
            except _PROVIDER_FAILURE_ERRORS as exc:
                logger.warning("提供方 %s 检索失败，已跳过: %s", source, exc)
                continue

            results[source] = self._dedupe(list(items))
        return results

    @staticmethod
    def _flatten(
        grouped: dict[SourceType, list[AudioItem]],
    ) -> list[AudioItem]:
        """把按来源分组的结果按注册表顺序扁平化为单一列表。"""
        return [item for items in grouped.values() for item in items]

    def search(
        self,
        keyword: str,
        limit_per_source: int = 20,
        *,
        limit: int | None = None,
    ) -> dict[SourceType, list[AudioItem]]:
        """在所有可用且声明 SEARCH 能力的提供方中搜索，按来源分组返回。

        ``limit`` 为旧版关键字参数，兼容既有调用；显式传入时覆盖
        ``limit_per_source``。
        """
        resolved = self._resolve_limit(limit_per_source, limit)
        return self._collect(keyword, resolved, set())

    def search_grouped_sorted(
        self,
        keyword: str,
        limit_per_source: int = 20,
        *,
        limit: int | None = None,
    ) -> dict[SourceType, list[AudioItem]]:
        """与 :meth:`search` 相同，但把可播放的内容排到展示顺序前面。

        排序是纯展示层的重排，不改变任何条目的可播放性：``can_play()``
        仍是唯一事实来源，本方法既不新增播放地址也不改动提供方能力。

        * 来源层面：含至少一个可播放条目的来源优先；两类来源内部均按
          原始注册顺序排列（稳定排序）。
        * 条目层面：每个来源内可播放条目优先；两层内部保持原有相对顺序
          （``sorted`` 的稳定排序 + ``not can_play()`` 键）。
        """
        grouped = self.search(keyword, limit_per_source, limit=limit)
        return self._sort_grouped(grouped)

    @staticmethod
    def _sort_grouped(
        grouped: dict[SourceType, list[AudioItem]],
    ) -> dict[SourceType, list[AudioItem]]:
        """纯函数：按“可播放优先”重排分组结果，不修改入参。"""
        # 每个来源内部：可播放条目优先，保留各层内相对顺序。
        ordered_lists: dict[SourceType, list[AudioItem]] = {
            source: sorted(items, key=lambda item: not item.can_play())
            for source, items in grouped.items()
        }

        # 来源层面：含可播放条目的来源优先，其余来源随后；各类内部稳定。
        playable_sources = [
            source
            for source, items in grouped.items()
            if any(item.can_play() for item in items)
        ]
        link_only_sources = [
            source for source in grouped if source not in playable_sources
        ]
        ordered_sources = playable_sources + link_only_sources

        # 返回新字典，不改动入参分组对象。
        return {source: ordered_lists[source] for source in ordered_sources}

    def search_flat(self, keyword: str, limit_per_source: int = 20) -> list[AudioItem]:
        """与 :meth:`search` 相同，但把所有来源的结果扁平化为单一列表。"""
        grouped = self.search(keyword, limit_per_source)
        return self._flatten(grouped)

    def search_sorted(
        self,
        keyword: str,
        limit_per_source: int = 20,
        *,
        limit: int | None = None,
    ) -> list[AudioItem]:
        """扁平化搜索并把可播放条目全局稳定地排在仅跳转条目之前。"""
        grouped = self.search(keyword, limit_per_source, limit=limit)
        flat = self._flatten(grouped)
        return sorted(flat, key=lambda item: not item.can_play())

    def search_capable(
        self,
        keyword: str,
        required: set[Capability],
        limit_per_source: int = 20,
    ) -> list[AudioItem]:
        """仅让声明全部 ``required`` 能力的提供方参与搜索，扁平化返回。

        例如 ``required={Capability.PLAY}`` 时只有本地这类可播放提供方参与，
        网易云/QQ 音乐等无播放能力的提供方被自然排除，不会出现伪造的可播放内容。
        """
        grouped = self._collect(keyword, limit_per_source, set(required))
        return self._flatten(grouped)

    def providers_with(self, capability: Capability) -> list[Provider]:
        """返回声明了指定能力的全部已注册提供方（不检查可用性）。"""
        return [provider for provider in self._registry.all() if provider.supports(capability)]


class SearchService:
    """统一搜索门面：持有注册表与聚合器，对上层提供单一调用入口。"""

    def __init__(self, registry: ProviderRegistry | None = None):
        """构造门面；未传入注册表时自动创建一个空注册表。"""
        self._registry = registry if registry is not None else ProviderRegistry()
        self._aggregator = SearchAggregator(self._registry)

    @property
    def registry(self) -> ProviderRegistry:
        """底层注册表。"""
        return self._registry

    @property
    def aggregator(self) -> SearchAggregator:
        """底层聚合器。"""
        return self._aggregator

    def register(self, provider: Provider) -> None:
        """注册提供方到底层注册表。"""
        self._registry.register(provider)

    def search(
        self,
        keyword: str,
        limit_per_source: int = 20,
        *,
        limit: int | None = None,
    ) -> dict[SourceType, list[AudioItem]]:
        """按来源分组搜索（透传聚合器）。"""
        return self._aggregator.search(keyword, limit_per_source, limit=limit)

    def search_grouped_sorted(
        self,
        keyword: str,
        limit_per_source: int = 20,
        *,
        limit: int | None = None,
    ) -> dict[SourceType, list[AudioItem]]:
        """分组搜索并把可播放来源/条目排在前面。

        通过 :meth:`search` 获取分组，保持单一检索入口（便于替换/打桩），
        再交由聚合器的纯函数完成展示层重排。
        """
        grouped = self.search(keyword, limit_per_source, limit=limit)
        return self._aggregator._sort_grouped(grouped)

    def search_flat(self, keyword: str, limit_per_source: int = 20) -> list[AudioItem]:
        """扁平化搜索（透传聚合器）。"""
        return self._aggregator.search_flat(keyword, limit_per_source)

    def search_sorted(
        self,
        keyword: str,
        limit_per_source: int = 20,
        *,
        limit: int | None = None,
    ) -> list[AudioItem]:
        """扁平化搜索并把可播放条目排在前面（透传聚合器）。"""
        return self._aggregator.search_sorted(keyword, limit_per_source, limit=limit)

    def search_capable(
        self,
        keyword: str,
        required: set[Capability],
        limit_per_source: int = 20,
    ) -> list[AudioItem]:
        """按能力过滤搜索（透传聚合器）。"""
        return self._aggregator.search_capable(keyword, required, limit_per_source)

    def playable_results(self, keyword: str, limit_per_source: int = 20) -> list[AudioItem]:
        """只返回声明 PLAY 能力的提供方给出的可直接播放结果。"""
        return self._aggregator.search_capable(
            keyword, {Capability.PLAY}, limit_per_source
        )

    def providers_with(self, capability: Capability) -> list[Provider]:
        """返回声明指定能力的提供方（透传聚合器）。"""
        return self._aggregator.providers_with(capability)
