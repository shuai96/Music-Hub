"""Internet Archive 开放音频提供方：公共领域 / CC 授权音频，应用内可应用直链播放。

本适配器仅使用 archive.org 公开 API 返回的公共领域/CC 授权音频及其直链，不破解、不绕过 DRM、不访问付费内容.

Internet Archive 的 advancedsearch / metadata 接口公开可用，无需密钥、登录或 Cookie。
本适配器严格遵循以下原则：

* 搜索只查询 ``mediatype:audio``，且仅对最终返回（不超过 limit）的条目调用
  ``metadata/<identifier>`` 解析真实音频直链，避免无界请求；
* 只有 metadata 中真实存在的音频文件名才会拼出 ``https://archive.org/download/...``
  直链并赋予 ``PLAY`` 能力；找不到音频文件时条目不可播放，仅保留官方详情页引导；
* 不构造、不伪造任何播放地址；不访问需登录或付费的内容；
* 网络或解析失败一律降级为空列表 / None，绝不影响上层聚合搜索。
"""

from __future__ import annotations

from urllib.parse import quote

from app.logging_config import get_logger
from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.errors import NetworkError, ParseError
from infrastructure.network import HttpClient, RequestManager
from providers.base import BaseProvider

logger = get_logger("providers.internet_archive.adapter")

# 公开 API 使用的显式 User-Agent（标识 MusicHub 桌面端，不含任何凭据）。
_IA_USER_AGENT = "MusicHub/0.1 (+desktop; InternetArchiveProvider)"
_IA_HEADERS = {"Accept": "application/json"}

_SEARCH_ENDPOINT = "https://archive.org/advancedsearch.php"
_METADATA_ENDPOINT = "https://archive.org/metadata/"
_DOWNLOAD_BASE = "https://archive.org/download/"
_COVER_BASE = "https://archive.org/services/img/"
_DETAILS_BASE = "https://archive.org/details/"

# 搜索需要返回的字段。creator 可能是字符串或列表，统一在解析层处理。
_SEARCH_FIELDS = ["identifier", "title", "creator", "mediatype", "year"]

# 只有这些后缀才被认为是 archive.org metadata 中真实可播放的音频文件。
# 顺序即优先级：优先 .mp3，其次 .m4a/.ogg/.flac。
_PLAYABLE_SUFFIXES = (".mp3", ".m4a", ".ogg", ".flac")

# 含真实音频直链的条目能力。
_ITEM_CAPABILITIES = frozenset(
    {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}
)
# 无直链的条目：可搜索/详情，但不含 PLAY（仅引导至官方详情页）。
_ITEM_CAPABILITIES_NO_PLAY = frozenset(
    {Capability.SEARCH, Capability.GET_DETAIL}
)

# 解析/网络异常一律降级，不向上抛出。
_DEGRADE_EXCEPTIONS = (NetworkError, ParseError, KeyError, TypeError, ValueError)


class InternetArchiveProvider(BaseProvider):
    """Internet Archive 开放音频适配器（合法音源，存在直链时应用内可播放）。"""

    def __init__(self, request_manager: RequestManager | None = None) -> None:
        """构造提供方；未注入请求管理器时自建带显式 UA 的请求链。

        :param request_manager: 可选的共享 RequestManager；注入可传入基于
            MockTransport 的 RequestManager 用于测试。为 None 时自建
            HttpClient + RequestManager。构造过程不发任何网络请求。
            公共 API 无需 client_id / 密钥 / 登录。
        """
        if request_manager is not None:
            self._manager = request_manager
            self._client = getattr(request_manager, "_client", None)
        else:
            self._client = HttpClient(
                user_agent=_IA_USER_AGENT,
                headers=_IA_HEADERS,
            )
            self._manager = RequestManager(self._client)

    @property
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""
        return SourceType.INTERNET_ARCHIVE

    @property
    def display_name(self) -> str:
        """展示名称。"""
        return "Internet Archive 开放音频"

    def get_capabilities(self) -> set[Capability]:
        """声明能力：搜索、详情；存在真实音频直链的条目可直接播放。"""
        return set(_ITEM_CAPABILITIES)

    def is_available(self) -> bool:
        """公共 API 无需凭据，构造完成即视为可用；不发网络请求。"""
        return True

    # ------------------------------------------------------------------
    # 对外能力
    # ------------------------------------------------------------------
    def search(self, keyword: str, limit: int = 20) -> list[AudioItem]:
        """按关键词搜索公共音频，失败时降级为空列表。

        先调用 advancedsearch 得到条目，再仅为最终返回（不超过 limit）的条目
        解析 metadata 音频直链；单个条目 metadata 失败时保留该条目为仅链接。
        """
        try:
            payload = self._manager.get_json(
                _SEARCH_ENDPOINT,
                params={
                    "q": f"mediatype:audio AND ({keyword})",
                    "fl[]": list(_SEARCH_FIELDS),
                    "rows": limit,
                    "page": 1,
                    "output": "json",
                },
                retries=0,
                backoff=0,
            )
            docs = self._docs_from(payload)
        except _DEGRADE_EXCEPTIONS as exc:
            logger.warning("Internet Archive 搜索失败，降级为空列表: %s", exc)
            return []

        items: list[AudioItem] = []
        for doc in docs[:limit]:
            if not isinstance(doc, dict):
                continue
            identifier = str(doc.get("identifier") or "")
            if not identifier:
                continue

            # 单条目 metadata 失败不应影响整批搜索：保留为仅链接条目。
            try:
                playable_url = self._resolve_audio_url(identifier)
            except _DEGRADE_EXCEPTIONS as exc:
                logger.debug(
                    "Internet Archive 条目 %s 元数据解析失败，保留为仅链接: %s",
                    identifier,
                    exc,
                )
                playable_url = None

            try:
                items.append(self._doc_to_item(doc, identifier, playable_url))
            except _DEGRADE_EXCEPTIONS as exc:
                logger.debug(
                    "Internet Archive 条目 %s 归一化失败，跳过: %s", identifier, exc
                )
        return items

    def get_detail(self, item_id: str) -> AudioItem | None:
        """按 ``identifier`` 获取条目详情；不存在或失败时返回 None。

        若 metadata 中不存在音频文件，则返回仅含官方链接的不可播放条目
        （与搜索的降级策略一致）。
        """
        try:
            identifier = str(item_id)
            payload = self._manager.get_json(
                f"{_METADATA_ENDPOINT}{quote(identifier, safe='')}",
                retries=0,
                backoff=0,
            )
            if not isinstance(payload, dict):
                raise ParseError("Internet Archive metadata 响应格式异常")
            meta = payload.get("metadata")
            if not isinstance(meta, dict):
                return None

            resolved_id = str(meta.get("identifier") or identifier)
            playable_url = None
            name = self._pick_audio_file(payload.get("files"))
            if name:
                playable_url = self._audio_url(resolved_id, name)

            doc = {
                "identifier": resolved_id,
                "title": meta.get("title") or "",
                "creator": meta.get("creator"),
                "license": meta.get("license"),
                "rights": meta.get("rights"),
            }
            return self._doc_to_item(doc, resolved_id, playable_url)
        except _DEGRADE_EXCEPTIONS as exc:
            logger.warning("Internet Archive 获取详情失败，降级为 None: %s", exc)
            return None

    def close(self) -> None:
        """关闭底层 HttpClient（供生命周期关停使用）。"""
        if self._client is not None:
            self._client.close()
        else:
            close = getattr(self._manager, "close", None)
            if callable(close):
                close()

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _resolve_audio_url(self, identifier: str) -> str | None:
        """读取条目的 metadata，返回首个真实音频直链；无音频文件时返回 None。"""
        payload = self._manager.get_json(
            f"{_METADATA_ENDPOINT}{quote(identifier, safe='')}",
            retries=0,
            backoff=0,
        )
        if not isinstance(payload, dict):
            raise ParseError("Internet Archive metadata 响应格式异常")
        name = self._pick_audio_file(payload.get("files"))
        return self._audio_url(identifier, name) if name else None

    @staticmethod
    def _audio_url(identifier: str, name: str) -> str:
        """按官方下载路径拼接真实音频直链，仅对已知文件名做 URL 编码。"""
        return (
            f"{_DOWNLOAD_BASE}{quote(identifier, safe='')}/"
            f"{quote(name, safe='')}"
        )

    @staticmethod
    def _pick_audio_file(files: object) -> str | None:
        """从 metadata 的文件列表中挑选音频文件名，优先 .mp3。"""
        if not isinstance(files, list):
            return None
        # 按后缀优先级遍历，保证 .mp3 总是优于其它格式；同后缀取第一个。
        for suffix in (".mp3", ".m4a", ".ogg", ".flac"):
            for entry in files:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name")
                if isinstance(name, str) and name.lower().endswith(suffix):
                    return name
        return None

    @staticmethod
    def _join_creator(creator: object) -> str:
        """creator 字段可能是字符串或字符串列表，统一拼接为展示文本。"""
        if isinstance(creator, list):
            return ", ".join(str(part) for part in creator if part)
        if isinstance(creator, str):
            return creator
        return ""

    @classmethod
    def _docs_from(cls, payload: object) -> list:
        """安全提取 advancedsearch 响应的 ``response.docs`` 列表。"""
        if not isinstance(payload, dict):
            raise ParseError("Internet Archive 搜索响应格式异常")
        response = payload.get("response")
        if not isinstance(response, dict):
            raise ParseError("Internet Archive 搜索响应缺少 response")
        docs = response.get("docs")
        if docs is None:
            return []
        if not isinstance(docs, list):
            raise ParseError("Internet Archive 搜索 docs 并非列表")
        return docs

    @classmethod
    def _doc_to_item(cls, doc: dict, identifier: str, playable_url: str | None) -> AudioItem:
        """把一条搜索文档（或详情元数据）归一化为统一 AudioItem。"""
        doc = doc if isinstance(doc, dict) else {}
        extra: dict = {"identifier": identifier}
        for key in ("license", "rights"):
            value = doc.get(key)
            if value:
                extra[key] = value

        capabilities = (
            set(_ITEM_CAPABILITIES)
            if playable_url
            else set(_ITEM_CAPABILITIES_NO_PLAY)
        )
        return BaseProvider._make_item(
            item_id=identifier,
            title=str(doc.get("title") or ""),
            source=SourceType.INTERNET_ARCHIVE,
            content_type=ContentType.MUSIC,
            artist=cls._join_creator(doc.get("creator")),
            cover_url=f"{_COVER_BASE}{quote(identifier, safe='')}",
            duration_ms=0,
            playable_url=playable_url,
            official_url=f"{_DETAILS_BASE}{quote(identifier, safe='')}",
            capabilities=capabilities,
            extra=extra,
            album="",
        )
