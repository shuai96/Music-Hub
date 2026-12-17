"""网易云音乐提供方：仅官方跳转 + 公开网页数据的只读展示。

本模块仅实现官方跳转与公开网页数据的搜索/信息展示；不提供播放、不访问会员内容、不绕过 DRM、不模拟登录；网页接口为非官方接口，稳定性与合规性由使用者自行评估，生产环境需获得平台授权。

能力分层：

* 层级 A（完全合规）：构造官方页面链接，通过 :meth:`NeteaseProvider.open_official`
  交给系统浏览器打开。该层不依赖任何网页接口，即使层级 B 全部失效仍可用。
* 层级 B（只读、非官方）：访问 ``music.163.com`` 的公开网页 JSON 接口，仅做
  搜索/条目信息/歌单信息的展示，返回 :class:`AudioItem` 时一律不带播放地址、
  不含 ``PLAY`` 能力。网络或解析失败时降级为空列表/None，不影响层级 A。

法律边界：不破解、不绕过 DRM、不调用会员/付费专属播放接口、不模拟登录、
不使用用户 Cookie/凭据、不逆向加密参数（weapi/eapi 签名）。
"""

import logging
import webbrowser
from urllib.parse import quote

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.domain.models.playlist import Playlist
from core.errors import NetworkError, ParseError
from infrastructure.network import HttpClient, RequestManager
from providers.base import BaseProvider

logger = logging.getLogger(__name__)

# 公开网页接口使用的显式 User-Agent（非官方接口，需要声明浏览器标识）。
NETEASE_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 MusicHub-ReadOnly/0.1"
)
NETEASE_HEADERS = {
    "User-Agent": NETEASE_USER_AGENT,
    "Referer": "https://music.163.com/",
    "Accept": "application/json, text/plain, */*",
}

_BASE_URL = "https://music.163.com"
# 以下均为非官方公开网页接口，稳定性与合规性由使用者自行评估。
_SEARCH_ENDPOINT = f"{_BASE_URL}/api/search/get/web"
_DETAIL_ENDPOINT = f"{_BASE_URL}/api/song/detail"
_PLAYLIST_ENDPOINT = f"{_BASE_URL}/api/playlist/detail"

# 只读条目携带的能力：可跳官方页、可取详情，但绝不含 PLAY / DOWNLOAD。
_ITEM_CAPABILITIES = frozenset({Capability.OFFICIAL_LINK, Capability.GET_DETAIL})


class NeteaseProvider(BaseProvider):
    """网易云音乐适配器（层级 A 官方跳转 + 层级 B 公开网页只读展示）。"""

    def __init__(self, client: HttpClient | None = None) -> None:
        """构造提供方。

        :param client: 可选的共享 HttpClient；传入可注入 MockTransport 用于测试，
            为 None 时用带显式 UA 的默认客户端。构造过程不发任何网络请求。
        """
        self._client = client if client is not None else HttpClient(
            user_agent=NETEASE_USER_AGENT,
            headers=NETEASE_HEADERS,
        )
        self._manager = RequestManager(self._client)

    @property
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""
        return SourceType.NETEASE

    @property
    def display_name(self) -> str:
        """展示名称。"""
        return "网易云音乐"

    def get_capabilities(self) -> set[Capability]:
        """声明能力：官方跳转 + 搜索/详情/歌单只读展示，不含播放与下载。"""
        return {
            Capability.OFFICIAL_LINK,
            Capability.SEARCH,
            Capability.GET_DETAIL,
            Capability.GET_PLAYLIST,
        }

    def is_available(self) -> bool:
        """轻量级可用性检查：仅确认客户端已构建，不发真实网络请求。"""
        return self._client is not None and self._manager is not None

    # ------------------------------------------------------------------
    # 层级 A：官方链接（完全合规，不依赖任何网页接口）
    # ------------------------------------------------------------------
    @staticmethod
    def search_url(keyword: str) -> str:
        """构造官方搜索页链接，关键词按 URL 编码。"""
        return f"{_BASE_URL}/#/search/m/?s={quote(keyword, safe='')}&type=1"

    @staticmethod
    def song_url(song_id: str | int) -> str:
        """构造官方歌曲页链接。"""
        return f"{_BASE_URL}/#/song?id={quote(str(song_id), safe='')}"

    @staticmethod
    def playlist_url(playlist_id: str | int) -> str:
        """构造官方歌单页链接。"""
        return f"{_BASE_URL}/#/playlist?id={quote(str(playlist_id), safe='')}"

    @staticmethod
    def open_official(url: str) -> bool:
        """用系统默认浏览器打开官方页面（测试需 mock webbrowser.open）。"""
        return webbrowser.open(url)

    # ------------------------------------------------------------------
    # 层级 B：公开网页数据只读接口（非官方，仅做展示）
    # ------------------------------------------------------------------
    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        """按关键词只读搜索公开网页数据，失败时降级为空列表。

        非官方接口：访问 ``/api/search/get/web``，仅展示，不提供播放。
        """
        try:
            payload = self._manager.post_json(
                _SEARCH_ENDPOINT,
                data={
                    "s": keyword,
                    "type": "1",
                    "offset": "0",
                    "limit": str(limit),
                },
                headers=NETEASE_HEADERS,
                retries=0,
                backoff=0,
            )
            songs = self._songs_from(payload, "result", "songs")
            return [self._parse_song(song) for song in songs]
        except (NetworkError, ParseError) as exc:
            logger.warning("网易云音乐搜索失败，降级为空列表: %s", exc.message)
            return []

    def get_detail(self, item_id: str) -> AudioItem | None:
        """按 ID 只读获取歌曲公开信息，失败或不存在时返回 None。

        非官方接口：访问 ``/api/song/detail``，仅展示，不提供播放。
        """
        try:
            payload = self._manager.post_json(
                _DETAIL_ENDPOINT,
                data={"ids": f"[{item_id}]"},
                headers=NETEASE_HEADERS,
                retries=0,
                backoff=0,
            )
            data = self._require_dict(payload, "歌曲详情响应")
            songs = data.get("songs")
            if songs is None:
                return None
            if not isinstance(songs, list):
                raise ParseError("网易云音乐歌曲详情 songs 并非列表")
            if not songs:
                return None
            return self._parse_song(songs[0])
        except (NetworkError, ParseError) as exc:
            logger.warning("网易云音乐获取详情失败，降级为 None: %s", exc.message)
            return None

    def get_playlist(self, playlist_id: str) -> Playlist | None:
        """按 ID 只读获取歌单公开信息与其曲目 ID，失败时返回 None。

        非官方接口：访问 ``/api/playlist/detail``，仅展示，不提供播放。
        """
        try:
            payload = self._manager.post_json(
                _PLAYLIST_ENDPOINT,
                data={"id": str(playlist_id)},
                headers=NETEASE_HEADERS,
                retries=0,
                backoff=0,
            )
            data = self._require_dict(payload, "歌单响应")
            result = self._require_dict(data.get("result"), "歌单结果")
            tracks = result.get("tracks") or []
            if not isinstance(tracks, list):
                raise ParseError("网易云音乐歌单 tracks 并非列表")
            item_ids = [
                str(track.get("id"))
                for track in tracks
                if isinstance(track, dict) and track.get("id") is not None
            ]
            cover = result.get("coverImgUrl") or result.get("cover")
            return Playlist(
                id=str(playlist_id),
                title=result.get("name") or "",
                description=result.get("description") or "",
                cover_url=cover if isinstance(cover, str) else None,
                item_ids=item_ids,
            )
        except (NetworkError, ParseError) as exc:
            logger.warning("网易云音乐获取歌单失败，降级为 None: %s", exc.message)
            return None

    # ------------------------------------------------------------------
    # 解析辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _require_dict(value: object, context: str) -> dict:
        """校验值为字典，否则抛 ParseError。"""
        if not isinstance(value, dict):
            raise ParseError(f"网易云音乐{context}格式异常")
        return value

    def _songs_from(self, payload: object, container_key: str, songs_key: str) -> list:
        """从响应中安全提取歌曲/曲目列表，缺失或异常按空/ParseError 处理。"""
        data = self._require_dict(payload, "响应")
        container = data.get(container_key)
        if container is None:
            return []
        container = self._require_dict(container, container_key)
        songs = container.get(songs_key)
        if songs is None:
            return []
        if not isinstance(songs, list):
            raise ParseError(f"网易云音乐 {songs_key} 并非列表")
        return songs

    def _parse_song(self, raw: dict) -> AudioItem:
        """把公开接口返回的原始歌曲字典归一化为 AudioItem（只读）。"""
        raw = self._require_dict(raw, "歌曲条目")
        song_id = str(raw.get("id", ""))

        artists = raw.get("artists") or raw.get("ar") or []
        if isinstance(artists, list):
            artist = ", ".join(
                str(a.get("name", ""))
                for a in artists
                if isinstance(a, dict) and a.get("name")
            )
        else:
            artist = ""

        album = raw.get("album") or raw.get("al") or {}
        album = album if isinstance(album, dict) else {}
        album_name = str(album.get("name") or "")

        cover = album.get("picUrl") or raw.get("coverImgUrl")
        cover_url = cover if isinstance(cover, str) and cover else None

        duration = raw.get("duration") or raw.get("dt") or 0
        try:
            duration_ms = int(duration)
        except (TypeError, ValueError):
            duration_ms = 0

        return self._make_item(
            item_id=song_id,
            title=str(raw.get("name") or ""),
            source=SourceType.NETEASE,
            content_type=ContentType.MUSIC,
            artist=artist,
            album=album_name,
            cover_url=cover_url,
            duration_ms=duration_ms,
            playable_url=None,
            official_url=self.song_url(song_id),
            capabilities=set(_ITEM_CAPABILITIES),
            extra={},
        )
