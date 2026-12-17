"""核心抽象接口导出。"""

from core.interfaces.provider import Provider, SearchQuery
from core.interfaces.player import Player, PlaybackResource

__all__ = [
    "Provider",
    "SearchQuery",
    "Player",
    "PlaybackResource",
]
