"""Jamendo 音乐提供方：官方开放 API 上的合法、可直接在应用内播放的在线音源。

本适配器仅使用 Jamendo 官方开放 API 与 CC 授权/作者授权音源，播放其公开返回的正版流地址，不破解、不绕过 DRM、不访问会员内容。

能力分层与边界：

* 仅调用 Jamendo 官方公开接口 ``https://api.jamendo.com/v3.0/tracks/``，
  使用其返回的 ``stream`` / ``audio`` 正版流地址（https mp3）交给播放器。
* 不提供下载（无 ``DOWNLOAD``）、不跳官方页（Jamendo 条目可直接播放，
  故无 ``OFFICIAL_LINK``）、普通曲目不提供歌单能力（无 ``GET_PLAYLIST``，
  避免 UI 将其误标为“歌单”）。
* 网络或解析失败时一律降级为空列表 / None，绝不影响上层 UI；不构造、
  不伪造任何播放地址。使用方需自行申请并配置合法的 Jamendo API client id。
"""

from __future__ import annotations

import logging

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.errors import NetworkError, ParseError
from infrastructure.network import HttpClient, RequestManager
from providers.base import BaseProvider

logger = logging.getLogger(__name__)

# 官方 API 使用的显式 User-Agent（正式开放接口，标识桌面客户端）。
JAMENDO_USER_AGENT = "MusicHub/0.1 (+desktop; JamendoProvider)"
JAMENDO_HEADERS = {"Accept": "application/json"}

_TRACKS_ENDPOINT = "https://api.jamendo.com/v3.0/tracks/"

# 条目自身能力：含 PLAY，保证 can_play() 为真；不含 OFFICIAL_LINK / DOWNLOAD /
# GET_PLAYLIST。
_ITEM_CAPABILITIES = frozenset(
    {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}
)

# 搜索/详情/榜单解析时，这些异常都视为“不可用数据”，降级处理而非向上抛出。
_DEGRADE_EXCEPTIONS = (NetworkError, ParseError, KeyError, TypeError, ValueError)


class JamendoProvider(BaseProvider):
    """Jamendo 适配器（官方 API + CC/作者授权音源，可直接在应用内播放）。"""

    def __init__(
        self,
        client_id: str = "",
        request_manager: RequestManager | None = None,
    ) -> None:
        """构造提供方。

        :param client_id: Jamendo 官方开放 API 的 client id；为空时
            :meth:`is_available` 返回 False（不发任何网络请求）。
        :param request_manager: 可选的 shared RequestManager；传入可注入
            MockTransport 用于测试，为 None 时自建带显式 UA 的客户端。
            构造过程不发任何网络请求。
        """
        self._client_id = client_id
        if request_manager is not None:
            self._manager = request_manager
            self._client = getattr(request_manager, "_client", None)
        else:
            self._client = HttpClient(
                user_agent=JAMENDO_USER_AGENT,
                headers=JAMENDO_HEADERS,
            )
            self._manager = RequestManager(self._client)

    @property
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""
        return SourceType.JAMENDO

    @property
    def display_name(self) -> str:
        """展示名称。"""
        return "Jamendo 音乐"

    def get_capabilities(self) -> set[Capability]:
        """声明能力：搜索、详情、可直接播放；不含下载/官方跳转/歌单。"""
        return set(_ITEM_CAPABILITIES)

    def is_available(self) -> bool:
        """是否配置了 client id；不发任何网络请求。"""
        return bool(self._client_id)

    # ------------------------------------------------------------------
    # 对外能力
    # ------------------------------------------------------------------
    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        """按关键词搜索 Jamendo 曲目，失败时降级为空列表。"""
        try:
            return self._fetch_items(
                {
                    "client_id": self._client_id,
                    "format": "json",
                    "search": keyword,
                    "limit": limit,
                    "order": "popularity",
                    "include": "musicinfo",
                }
            )
        except _DEGRADE_EXCEPTIONS as exc:
            logger.warning("Jamendo 搜索失败，降级为空列表: %s", exc)
            return []

    def get_detail(self, item_id: str) -> AudioItem | None:
        """按 ID 获取曲目详情，不存在或失败时返回 None。"""
        try:
            items = self._fetch_items(
                {
                    "client_id": self._client_id,
                    "format": "json",
                    "id": item_id,
                    "include": "musicinfo",
                }
            )
        except _DEGRADE_EXCEPTIONS as exc:
            logger.warning("Jamendo 获取详情失败，降级为 None: %s", exc)
            return None
        return items[0] if items else None

    def get_charts(self, limit: int = 20) -> list[AudioItem]:
        """按热度取 Jamendo 曲目榜单（无关键词，order=popularity），失败降级为空列表。"""
        try:
            return self._fetch_items(
                {
                    "client_id": self._client_id,
                    "format": "json",
                    "limit": limit,
                    "order": "popularity",
                    "include": "musicinfo",
                }
            )
        except _DEGRADE_EXCEPTIONS as exc:
            logger.warning("Jamendo 获取榜单失败，降级为空列表: %s", exc)
            return []

    def close(self) -> None:
        """关闭底层 HttpClient（供生命周期关停使用）。"""
        if self._client is not None:
            self._client.close()
        else:
            self._manager.close()

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _fetch_items(self, params: dict) -> list[AudioItem]:
        """按参数调用官方 tracks 接口并把 results 归一化为条目列表。"""
        payload = self._manager.get_json(
            _TRACKS_ENDPOINT,
            params=params,
            retries=0,
            backoff=0,
        )
        return [self._to_item(raw) for raw in self._results_from(payload)]

    @staticmethod
    def _results_from(payload: object) -> list:
        """安全提取 Jamendo 响应的 ``results`` 列表；异常按 ParseError 处理。"""
        if not isinstance(payload, dict):
            raise ParseError("Jamendo 响应格式异常")
        results = payload.get("results")
        if results is None:
            return []
        if not isinstance(results, list):
            raise ParseError("Jamendo results 并非列表")
        return results

    @staticmethod
    def _to_item(raw: dict) -> AudioItem:
        """把 Jamendo 官方接口返回的曲目归一化为可播放的 AudioItem。"""
        stream = raw.get("stream") or raw.get("audio")
        playable_url = stream if isinstance(stream, str) and stream else None
        cover = raw.get("image")
        cover_url = cover if isinstance(cover, str) and cover else None
        duration_ms = int(raw.get("duration", 0) or 0) * 1000

        return BaseProvider._make_item(
            item_id=str(raw["id"]),
            title=str(raw.get("name") or ""),
            source=SourceType.JAMENDO,
            content_type=ContentType.MUSIC,
            artist=str(raw.get("artist_name") or ""),
            album=str(raw.get("album_name") or ""),
            cover_url=cover_url,
            duration_ms=duration_ms,
            playable_url=playable_url,
            official_url=None,
            capabilities=set(_ITEM_CAPABILITIES),
            extra={"license": raw.get("license"), "headers": {}},
        )
