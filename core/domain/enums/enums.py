"""领域层枚举定义。"""

from enum import Enum


class ContentType(str, Enum):
    """内容类型。"""

    MUSIC = "music"
    PODCAST = "podcast"
    AUDIOBOOK = "audiobook"
    LOCAL = "local"


class SourceType(str, Enum):
    """内容来源（同时作为提供方注册表的唯一标识）。"""

    LOCAL = "local"
    NETEASE = "netease"
    QQ_MUSIC = "qq_music"
    PODCAST_RSS = "podcast_rss"
    AUDIOBOOK_SOURCE = "audiobook_source"
    UNKNOWN = "unknown"
    JAMENDO = "jamendo"
    LIBRIVOX = "librivox"
    INTERNET_ARCHIVE = "internet_archive"
    WIKIMEDIA = "wikimedia"


class Capability(str, Enum):
    """提供方能力声明。"""

    SEARCH = "search"
    GET_DETAIL = "get_detail"
    GET_PLAYLIST = "get_playlist"
    PLAY = "play"
    DOWNLOAD = "download"
    OFFICIAL_LINK = "official_link"


class PlaybackState(str, Enum):
    """播放器状态。"""

    STOPPED = "stopped"
    PLAYING = "playing"
    PAUSED = "paused"
    LOADING = "loading"
    ERROR = "error"
