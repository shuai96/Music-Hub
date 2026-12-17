"""Wikimedia Commons 开放音频提供方。

本适配器仅使用 Wikimedia Commons 公开 MediaWiki API 返回的公共领域/CC 授权音频直链，不破解、不绕过 DRM、不访问付费内容。

Wikimedia Commons 的公开 MediaWiki API（``https://commons.wikimedia.org/w/api.php``）
无需密钥、登录或 Cookie，公开可用。本适配器严格遵循以下边界：

* 只调用上述公开 API，且只把响应 ``imageinfo`` 中返回的 ``upload.wikimedia.org``
  音频直链交给播放器；绝不拼接、猜测或伪造任何 URL。
* 仅保留 mime 以 ``audio/`` 开头或文件名以已知音频后缀结尾的文件；
  其余文件（图片、视频、无音频信息页）一律跳过。
* 能力仅声明 SEARCH / GET_DETAIL / PLAY：不提供下载、官方跳转能力标记或歌单。
  ``official_url`` 仅供 UI 展示来源，不作为 "OFFICIAL_LINK" 能力声明。
* 网络或解析失败一律降级为空列表 / None，绝不影响上层 UI。
"""

from __future__ import annotations

import re
from urllib.parse import quote

from app.logging_config import get_logger
from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.errors import NetworkError, ParseError
from infrastructure.network import HttpClient, RequestManager
from providers.base import BaseProvider

logger = get_logger(__name__)

# 公开 API 使用的显式 User-Agent（标识 MusicHub 桌面端，不含任何凭据）。
WIKIMEDIA_USER_AGENT = "MusicHub/0.1 (+desktop; WikimediaCommons-OpenAudio)"
WIKIMEDIA_HEADERS = {"Accept": "application/json"}

_API_URL = "https://commons.wikimedia.org/w/api.php"
_COMMONS_PAGE_BASE = "https://commons.wikimedia.org/wiki/"
_GSRSEARCH_SUFFIX = "filetype:audio"
_AUDIO_MIME_PREFIX = "audio/"
_AUDIO_SUFFIXES = (".ogg", ".mp3", ".m4a", ".flac", ".wav", ".opus")
_IIPROP = "url|mime|size|extmetadata"

# 条目能力：可搜索、可取详情、可直接播放；不含 DOWNLOAD / OFFICIAL_LINK /
# GET_PLAYLIST（避免 UI 误标）。
_ITEM_CAPABILITIES = frozenset(
    {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}
)

# 搜索/详情解析时，这些异常都视为“不可用数据”，降级处理而非向上抛出。
_DEGRADE_EXCEPTIONS = (NetworkError, ParseError, KeyError, TypeError, ValueError)

# extmetadata 字段值可能带简单 HTML 标签，按纯文本处理时剥离标签。
_HTML_TAG_RE = re.compile(r"<[^>]+>")


class WikimediaProvider(BaseProvider):
    """Wikimedia Commons 开放音频适配器（公共领域/CC 授权，可应用内播放）。"""

    def __init__(self, request_manager: RequestManager | None = None) -> None:
        """构造提供方；未注入请求管理器时自建带显式 UA 的请求链。

        :param request_manager: 可选的共享 RequestManager；注入可传入基于
            MockTransport 的 RequestManager 用于测试。构造过程不发任何网络请求。
            公开 API 无需 client_id / 密钥 / 登录。
        """
        if request_manager is not None:
            self._manager = request_manager
            self._client = getattr(request_manager, "_client", None)
        else:
            self._client = HttpClient(
                user_agent=WIKIMEDIA_USER_AGENT,
                headers=WIKIMEDIA_HEADERS,
            )
            self._manager = RequestManager(self._client)

    @property
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""
        return SourceType.WIKIMEDIA

    @property
    def display_name(self) -> str:
        """展示名称。"""
        return "Wikimedia Commons 开放音频"

    def get_capabilities(self) -> set[Capability]:
        """声明能力：搜索、详情、可直接播放；不含下载/官方跳转/歌单。"""
        return set(_ITEM_CAPABILITIES)

    def is_available(self) -> bool:
        """公开 API 无需凭据，构造完成即视为可用；不发网络请求。"""
        return True

    # ------------------------------------------------------------------
    # 对外能力
    # ------------------------------------------------------------------
    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        """按关键词搜索 Commons 音频文件，失败时降级为空列表。"""
        try:
            params = self._imageinfo_params()
            params.update(
                {
                    "generator": "search",
                    "gsrsearch": f"{keyword} {_GSRSEARCH_SUFFIX}",
                    "gsrnamespace": 6,
                    "gsrlimit": limit,
                }
            )
            payload = self._manager.get_json(
                _API_URL, params=params, retries=0, backoff=0
            )
            return self._items_from_pages(self._pages_from(payload))
        except _DEGRADE_EXCEPTIONS as exc:
            logger.warning("Wikimedia 搜索失败，降级为空列表: %s", exc)
            return []

    def get_detail(self, item_id: str) -> AudioItem | None:
        """按页面标题或 pageid 获取单个文件详情，失败或不存在时返回 None。"""
        try:
            ident = str(item_id)
            params = self._imageinfo_params()
            if ident.isdigit():
                params["pageids"] = ident
            else:
                title = ident if ident.startswith("File:") else f"File:{ident}"
                params["titles"] = title

            payload = self._manager.get_json(
                _API_URL, params=params, retries=0, backoff=0
            )
            items = self._items_from_pages(self._pages_from(payload))
            return items[0] if items else None
        except _DEGRADE_EXCEPTIONS as exc:
            logger.warning("Wikimedia 获取详情失败，降级为 None: %s", exc)
            return None

    def close(self) -> None:
        """关闭底层 HttpClient（供生命周期关停使用）。"""
        if self._client is not None:
            self._client.close()
        else:
            self._manager.close()

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _imageinfo_params() -> dict:
        """返回 imageinfo 查询的公共查询参数。"""
        return {
            "action": "query",
            "prop": "imageinfo",
            "iiprop": _IIPROP,
            "format": "json",
        }

    @staticmethod
    def _pages_from(payload: object) -> dict:
        """安全提取响应的 ``query.pages`` 字典；异常按 ParseError 处理。"""
        if not isinstance(payload, dict):
            raise ParseError("Wikimedia 响应格式异常")
        query = payload.get("query", {})
        if not isinstance(query, dict):
            raise ParseError("Wikimedia query 字段格式异常")
        pages = query.get("pages", {})
        if pages is None:
            return {}
        if not isinstance(pages, dict):
            raise ParseError("Wikimedia pages 并非字典")
        return pages

    @classmethod
    def _items_from_pages(cls, pages: dict) -> list[AudioItem]:
        """把 pages 字典归一化为可播放条目列表，跳过非音频/无直链页面。"""
        items: list[AudioItem] = []
        for pageid, page in pages.items():
            item = cls._item_from_page(pageid, page)
            if item is not None:
                items.append(item)
        return items

    @classmethod
    def _item_from_page(cls, pageid: object, page: object) -> AudioItem | None:
        """把一个 page 归一化为条目；非音频或缺少直链时返回 None。"""
        if not isinstance(page, dict):
            return None

        info_list = page.get("imageinfo")
        if not isinstance(info_list, list) or not info_list:
            return None
        info = info_list[0]
        if not isinstance(info, dict):
            return None

        mime = info.get("mime") or ""
        if not isinstance(mime, str):
            mime = str(mime)
        page_title = str(page.get("title") or "")
        if not cls._is_audio(mime, page_title):
            return None

        url = info.get("url")
        if not isinstance(url, str) or not url:
            return None

        extmetadata = info.get("extmetadata")
        if not isinstance(extmetadata, dict):
            extmetadata = {}
        artist = cls._plain_text(cls._meta_value(extmetadata, "Artist"))
        license_name = cls._meta_value(extmetadata, "LicenseShortName")

        title = (
            page_title[len("File:") :]
            if page_title.startswith("File:")
            else page_title
        )
        official_url = _COMMONS_PAGE_BASE + quote(page_title.replace(" ", "_"))

        return BaseProvider._make_item(
            item_id=page_title,
            title=title,
            source=SourceType.WIKIMEDIA,
            content_type=ContentType.MUSIC,
            artist=artist,
            cover_url=None,
            playable_url=url,
            official_url=official_url,
            capabilities=set(_ITEM_CAPABILITIES),
            extra={
                "pageid": str(pageid),
                "mime": mime,
                "license": license_name,
            },
        )

    @staticmethod
    def _meta_value(extmetadata: dict, key: str) -> str | None:
        """安全读取 extmetadata 中某字段的 ``value``；缺失返回 None。"""
        entry = extmetadata.get(key)
        if isinstance(entry, dict):
            value = entry.get("value")
            return value if isinstance(value, str) else None
        return None

    @staticmethod
    def _plain_text(value: str | None) -> str:
        """剥离简单 HTML 标签并返回纯文本。"""
        return _HTML_TAG_RE.sub("", value or "").strip()

    @staticmethod
    def _is_audio(mime: str, title: str) -> bool:
        """mime 以 audio/ 开头或文件名以已知音频后缀结尾时视为音频。"""
        return mime.startswith(_AUDIO_MIME_PREFIX) or title.lower().endswith(
            _AUDIO_SUFFIXES
        )
