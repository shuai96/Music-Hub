"""统一音频条目领域模型。"""

from dataclasses import dataclass, field

from core.domain.enums import Capability, ContentType, SourceType


@dataclass
class AudioItem:
    """跨平台统一音频条目。

    所有提供方（本地、各音乐平台、播客、有声书）的检索结果都归一化为
    该结构，供上层以统一方式展示与播放。
    """

    id: str
    title: str
    source: SourceType
    content_type: ContentType
    artist: str = ""
    album: str = ""
    cover_url: str | None = None
    duration_ms: int = 0
    playable_url: str | None = None
    official_url: str | None = None
    capabilities: set[Capability] = field(default_factory=set)
    extra: dict = field(default_factory=dict)

    def can_play(self) -> bool:
        """是否可以直接播放：需同时具备播放地址与 PLAY 能力。"""
        return bool(self.playable_url) and Capability.PLAY in self.capabilities

    def needs_official_link(self) -> bool:
        """是否需要引导至官方页面：无法直接播放但有官方链接时为真。"""
        return not self.can_play() and bool(self.official_url)
