"""页面包：提供领域条目到播放资源的统一转换助手。

助手仅做结构转换，不触发任何播放、网络或浏览器行为；是否真正播放由 UI
在用户点击时决定。
"""

from pathlib import Path

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.interfaces import PlaybackResource
from core.services.local_library_service import LocalTrack

__all__ = ["to_playback_resource", "local_track_to_audio_item"]


def to_playback_resource(item: AudioItem) -> PlaybackResource | None:
    """把可播放条目转换为播放资源；不可播放时返回 ``None``。

    法律边界：只有 ``can_play()`` 为真（具备播放地址与 PLAY 能力）的条目
    才会被转换成资源，链接型平台条目绝不进入播放器。
    """
    if not item.can_play() or not item.playable_url:
        return None
    return PlaybackResource(
        url=item.playable_url,
        title=item.title,
        source=item.source,
        content_type=item.content_type,
        duration_ms=item.duration_ms,
        cover_url=item.cover_url,
        headers=dict(item.extra.get("headers") or {}),
        artist=item.artist,
        id=item.id,
        extra=dict(item.extra),
    )


def local_track_to_audio_item(track: LocalTrack) -> AudioItem | None:
    """把本地曲目转换为可播放条目；路径无效时返回 ``None``。"""
    try:
        url = Path(track.path).as_uri()
    except (ValueError, OSError):
        return None
    return AudioItem(
        id=track.path,
        title=track.title or Path(track.path).stem,
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
        artist=track.artist,
        album=track.album,
        cover_url=None,
        duration_ms=track.duration_ms,
        playable_url=url,
        official_url=None,
        capabilities={Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY},
        extra={"path": track.path, "size": track.size},
    )
