"""QQ音乐提供方适配器：仅官方跳转 + 公开网页数据的只读展示。

本模块仅实现官方跳转与公开网页数据的搜索/信息展示；不提供播放、不访问会员内容、不绕过 DRM、不模拟登录；网页接口为非官方接口，稳定性与合规性由使用者自行评估，生产环境需获得平台授权。

能力分为两层：

* Tier A（完全合规）：构造官方 ``https://y.qq.com/...`` 链接并用系统浏览器打开。
  该层不依赖任何网络接口，即使 Tier B 全部失效也始终可用。
* Tier B（非官方、只读）：读取公开网页接口的搜索/歌曲信息/歌单信息，仅用于
  展示，不解析任何加密签名（如 sign/vkey），不触碰会员或付费专属接口。

所有 HTTP 调用统一复用 :mod:`infrastructure.network` 的 ``HttpClient``。
"""

from __future__ import annotations

import json
import logging
import re
import webbrowser
from urllib.parse import quote

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.domain.models.playlist import Playlist
from core.errors import NetworkError, ParseError
from infrastructure.network import HttpClient
from providers.base import BaseProvider

logger = logging.getLogger(__name__)

# 官方站点与非官方公开网页接口地址（Tier B 均为非官方接口，可能随时变更）。
QQMUSIC_SITE = "https://y.qq.com"
SEARCH_ENDPOINT = "https://c.y.qq.com/soso/fcgi-bin/client_search_cp"
DETAIL_ENDPOINT = "https://c.y.qq.com/v8/fcg-bin/fcg_play_single_song.fcg"
PLAYLIST_ENDPOINT = "https://c.y.qq.com/v8/fcg-bin/fcg_v8_playlist_cp.fcg"

# 显式请求头：以普通浏览器标识访问公开网页接口，并带上来源页。
QQMUSIC_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
REQUEST_HEADERS = {
    "User-Agent": QQMUSIC_UA,
    "Referer": QQMUSIC_SITE + "/",
}

# 条目自身能力：只读展示 + 官方跳转，绝不包含 PLAY / DOWNLOAD。
ITEM_CAPABILITIES = {
    Capability.SEARCH,
    Capability.GET_DETAIL,
    Capability.OFFICIAL_LINK,
}

# 成功返回码：部分公开接口省略 code，故把 None 也视为可接受。
_SUCCESS_CODES = {0, "0", None}

# QQ音乐封面图公开拼接规则（albummid -> 300x300 图片）。
_ALBUM_COVER_BASE = "https://y.qq.com/music/photo_new/T002R300x300M000"

# JSONP 回调包裹，例如 ``callback({...});`` 或 ``a.b.c({...})``。
_JSONP_RE = re.compile(r"^[\w$.]+\s*\((?P<payload>.*)\)\s*;?\s*$", re.DOTALL)


def _strip_jsonp(text: str) -> str:
    """若响应被 JSONP 回调包裹则剥掉外壳，否则原样返回。"""
    stripped = text.strip()
    match = _JSONP_RE.match(stripped)
    if match:
        return match.group("payload").strip()
    return stripped


class QQMusicProvider(BaseProvider):
    """QQ音乐适配器：官方跳转（Tier A）+ 只读公开数据展示（Tier B）。

    构造时可注入一个已配置好的 ``HttpClient``（例如测试中使用
    ``httpx.MockTransport``），不注入时自行创建并持有默认客户端。
    """

    def __init__(self, client: HttpClient | None = None) -> None:
        """初始化；``client`` 为 None 时使用带显式 UA 的默认客户端。"""
        self._owns_client = client is None
        self._client = client if client is not None else HttpClient(
            user_agent=QQMUSIC_UA,
            headers={"Referer": QQMUSIC_SITE + "/"},
        )

    # ------------------------------------------------------------------
    # BaseProvider 要求实现的接口
    # ------------------------------------------------------------------
    @property
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""
        return SourceType.QQ_MUSIC

    @property
    def display_name(self) -> str:
        """展示名称。"""
        return "QQ音乐"

    def get_capabilities(self) -> set[Capability]:
        """只读能力 + 官方跳转；不声明 PLAY / DOWNLOAD。"""
        return {
            Capability.OFFICIAL_LINK,
            Capability.SEARCH,
            Capability.GET_DETAIL,
            Capability.GET_PLAYLIST,
        }

    def is_available(self) -> bool:
        """轻量级可用性检查：Tier A 始终可用，不发起任何真实网络请求。"""
        return True

    # ------------------------------------------------------------------
    # Tier A：官方跳转（完全合规，不依赖网络接口）
    # ------------------------------------------------------------------
    def search_url(self, keyword: str) -> str:
        """构造官方搜索页链接，关键词做 URL 编码。"""
        return f"{QQMUSIC_SITE}/n/ryqq/search?w={quote(keyword, safe='')}"

    def song_url(self, song_mid: str) -> str:
        """构造官方歌曲详情链接。"""
        return f"{QQMUSIC_SITE}/n/ryqq/songDetail/{quote(str(song_mid), safe='')}"

    def playlist_url(self, playlist_id: str) -> str:
        """构造官方歌单详情链接。"""
        return f"{QQMUSIC_SITE}/n/ryqq/playlist/{quote(str(playlist_id), safe='')}"

    def open_official(self, url: str) -> bool:
        """用系统默认浏览器打开官方页面，返回是否成功调起。"""
        return webbrowser.open(url)

    # ------------------------------------------------------------------
    # Tier B：公开网页数据（非官方接口，只读展示）
    # ------------------------------------------------------------------
    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        """搜索歌曲（非官方公开接口，只读）。

        失败时降级为空列表，保证 Tier A 官方跳转仍可正常使用。
        """
        try:
            payload = self._fetch_json(
                SEARCH_ENDPOINT,
                {"w": keyword, "p": 1, "n": max(1, limit), "format": "json"},
            )
            raw_songs = self._extract_song_list(payload)
        except (NetworkError, ParseError) as exc:
            logger.warning("QQ音乐搜索失败，降级为空列表: %s", exc.message)
            return []

        items = [self._parse_song(raw) for raw in raw_songs]
        return items[: max(1, limit)]

    def get_detail(self, item_id: str) -> AudioItem | None:
        """按歌曲 mid 获取详情（非官方公开接口，只读）。

        失败或查无此曲时降级为 ``None``。
        """
        try:
            payload = self._fetch_json(
                DETAIL_ENDPOINT,
                {"songmid": item_id, "format": "json"},
            )
        except (NetworkError, ParseError) as exc:
            logger.warning("QQ音乐歌曲详情获取失败，降级为 None: %s", exc.message)
            return None

        if not isinstance(payload, dict) or payload.get("code") not in _SUCCESS_CODES:
            return None

        data = payload.get("data")
        raw: dict | None = None
        if isinstance(data, list) and data and isinstance(data[0], dict):
            raw = data[0]
        elif isinstance(data, dict):
            raw = data
        if raw is None:
            return None

        item = self._parse_song(raw)
        return item if item.id else None

    def get_playlist(self, playlist_id: str) -> Playlist | None:
        """按歌单 ID 获取公开歌单信息（非官方公开接口，只读）。

        返回归一化的 :class:`Playlist`；失败时降级为 ``None``。
        """
        try:
            payload = self._fetch_json(
                PLAYLIST_ENDPOINT,
                {"id": playlist_id, "format": "json"},
            )
        except (NetworkError, ParseError) as exc:
            logger.warning("QQ音乐歌单信息获取失败，降级为 None: %s", exc.message)
            return None

        if not isinstance(payload, dict) or payload.get("code") not in _SUCCESS_CODES:
            return None

        data = payload.get("data")
        cdlist = data.get("cdlist") if isinstance(data, dict) else None
        if not isinstance(cdlist, list) or not cdlist or not isinstance(cdlist[0], dict):
            return None

        info = cdlist[0]
        item_ids: list[str] = []
        for song in info.get("songlist") or []:
            if isinstance(song, dict):
                mid = str(song.get("songmid") or song.get("mid") or "")
                if mid:
                    item_ids.append(mid)

        return Playlist(
            id=str(info.get("dissid") or playlist_id),
            title=str(info.get("dissname") or ""),
            description=str(info.get("desc") or ""),
            cover_url=info.get("logo") or None,
            item_ids=item_ids,
        )

    # ------------------------------------------------------------------
    # 内部辅助方法
    # ------------------------------------------------------------------
    def _fetch_json(self, url: str, params: dict) -> dict | list:
        """GET 公开网页接口并解析 JSON（兼容 JSONP 包裹）。

        传输层异常由 ``HttpClient`` 映射为 ``NetworkError``；JSONP 剥离后的
        解码失败映射为 ``ParseError``，交由上层降级处理。
        """
        response = self._client.get(url, params=params, headers=REQUEST_HEADERS)
        self._client.ensure_ok(response)
        try:
            return json.loads(_strip_jsonp(response.text))
        except ValueError as exc:
            raise ParseError(f"QQ音乐响应解析失败: {exc}", cause=exc) from exc

    @staticmethod
    def _extract_song_list(payload: dict | list) -> list[dict]:
        """从搜索响应中提取歌曲原始列表，结构异常时抛 ``ParseError``。"""
        if not isinstance(payload, dict):
            raise ParseError("QQ音乐搜索响应格式异常")
        if payload.get("code") not in _SUCCESS_CODES:
            raise ParseError(f"QQ音乐搜索返回错误码: {payload.get('code')}")

        data = payload.get("data")
        song_block = data.get("song") if isinstance(data, dict) else None
        raw_list = song_block.get("list") if isinstance(song_block, dict) else None
        if not isinstance(raw_list, list):
            raise ParseError("QQ音乐搜索响应缺少歌曲列表")
        return [raw for raw in raw_list if isinstance(raw, dict)]

    def _parse_song(self, raw: dict) -> AudioItem:
        """把 QQ音乐歌曲原始数据归一化为 :class:`AudioItem`。

        同时兼容搜索接口（``songname``/``albumname``）与详情接口
        （``name``/``album`` 对象）的字段命名差异。
        """
        mid = str(raw.get("songmid") or raw.get("mid") or raw.get("songid") or "")
        title = str(raw.get("songname") or raw.get("name") or raw.get("title") or "")

        singers = raw.get("singer") or []
        if isinstance(singers, str):
            artist = singers
        else:
            artist = ", ".join(
                str(s.get("name", ""))
                for s in singers
                if isinstance(s, dict) and s.get("name")
            )

        album_raw = raw.get("album")
        if isinstance(album_raw, dict):
            album = str(album_raw.get("name") or album_raw.get("title") or "")
            album_mid = str(album_raw.get("mid") or album_raw.get("albummid") or "")
        else:
            album = str(album_raw or raw.get("albumname") or "")
            album_mid = str(raw.get("albummid") or "")

        cover_url = f"{_ALBUM_COVER_BASE}{album_mid}.jpg" if album_mid else None

        interval = raw.get("interval")
        duration_ms = 0
        if interval is not None:
            try:
                duration_ms = int(float(interval) * 1000)
            except (TypeError, ValueError):
                duration_ms = 0

        return self._make_item(
            item_id=mid,
            title=title,
            source=SourceType.QQ_MUSIC,
            content_type=ContentType.MUSIC,
            artist=artist,
            album=album,
            cover_url=cover_url,
            duration_ms=duration_ms,
            playable_url=None,
            official_url=self.song_url(mid),
            capabilities=set(ITEM_CAPABILITIES),
            extra={"albummid": album_mid},
        )

    def close(self) -> None:
        """关闭自己持有的客户端；注入的客户端由调用方自行管理。"""
        if self._owns_client:
            self._client.close()
