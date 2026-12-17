"""内容提供方抽象接口。

所有平台适配器（本地、音乐平台、播客、有声书）均实现该接口，
核心层由此与具体来源解耦。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem


@dataclass
class SearchQuery:
    """搜索查询条件（便于后续扩展过滤项，当前 search 仍接收字符串）。"""

    keyword: str
    limit: int = 20
    content_type: ContentType | None = None
    source: SourceType | None = None


class Provider(ABC):
    """提供方接口：描述一个可检索/可获取详情的内容来源。"""

    @property
    @abstractmethod
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""

    @property
    @abstractmethod
    def display_name(self) -> str:
        """展示名称。"""

    @abstractmethod
    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        """按关键词搜索，返回归一化条目列表。"""

    @abstractmethod
    def get_detail(self, item_id: str) -> AudioItem | None:
        """按 ID 获取条目详情，不存在返回 None。"""

    @abstractmethod
    def get_capabilities(self) -> set[Capability]:
        """返回该提供方支持的能力集合。"""

    def is_available(self) -> bool:
        """当前是否可用，默认可用；子类可按需覆盖。"""
        return True

    def supports(self, cap: Capability) -> bool:
        """是否支持指定能力。"""
        return cap in self.get_capabilities()
