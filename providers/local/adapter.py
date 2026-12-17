"""本地音乐提供方：把用户导入的本地音频作为可直接播放的来源。

这是第一个支持 ``PLAY`` 的来源——本地文件用 ``file://`` URI 直接交给播放器；
全程不联网、不绕过 DRM、不触碰会员或付费内容。受保护/损坏文件在导入阶段
只记录日志并降级，从不做任何保护剥离。
"""

from __future__ import annotations

from pathlib import Path

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.services.local_library_service import (
    LocalLibraryService,
    LocalTrack,
    parse_local_tags,
)
from providers.base import BaseProvider

# 条目自身能力：含 PLAY，保证 can_play() 为真；不含 OFFICIAL_LINK / DOWNLOAD。
_ITEM_CAPABILITIES = {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}


def _as_uri(path: str) -> str | None:
    """把路径转为 file:// URI；无效路径返回 None。"""
    if not path:
        return None
    try:
        return Path(path).as_uri()
    except ValueError:
        try:
            return Path(path).resolve().as_uri()
        except (OSError, ValueError):
            return None


class LocalProvider(BaseProvider):
    """本地音频适配器（无网络请求，来源始终可用）。"""

    def __init__(self, library: LocalLibraryService | None = None) -> None:
        """构造提供方；未注入音乐库时自建一个空的内存库。"""
        self._library = library if library is not None else LocalLibraryService()

    @property
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""
        return SourceType.LOCAL

    @property
    def display_name(self) -> str:
        """展示名称。"""
        return "本地音乐"

    @property
    def library(self) -> LocalLibraryService:
        """当前使用的本地音乐库。"""
        return self._library

    def get_capabilities(self) -> set[Capability]:
        """声明能力：搜索、详情、可直接播放。"""
        return {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}

    def is_available(self) -> bool:
        """本地文件不依赖网络，始终可用。"""
        return True

    def parse_tags(self, path: str | Path) -> LocalTrack | None:
        """解析本地文件标签（委托服务层；mutagen 缺失时退化为文件名）。"""
        return parse_local_tags(path)

    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        """按标题/艺术家/专辑匹配已导入曲目，返回可播放条目。"""
        return [self._to_item(track) for track in self._library.search(keyword, limit)]

    def get_detail(self, item_id: str) -> AudioItem | None:
        """按稳定 ID（绝对路径）获取本地曲目详情。"""
        track = self._library.get_by_id(item_id)
        return self._to_item(track) if track is not None else None

    @staticmethod
    def _to_item(track: LocalTrack) -> AudioItem:
        """把本地曲目归一化为可播放的 AudioItem。"""
        return AudioItem(
            id=track.path,
            title=track.title or Path(track.path).stem,
            source=SourceType.LOCAL,
            content_type=ContentType.MUSIC,
            artist=track.artist,
            album=track.album,
            cover_url=_as_uri(track.cover_path) if track.cover_path else None,
            duration_ms=track.duration_ms,
            playable_url=_as_uri(track.path),
            official_url=None,
            capabilities=set(_ITEM_CAPABILITIES),
            extra={"path": track.path, "size": track.size},
        )
