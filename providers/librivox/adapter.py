"""LibriVox 公共领域有声书提供方。

本适配器仅使用 LibriVox 公共领域有声书的公开 API 与其返回的公有领域音频直链，不破解、不绕过 DRM、不访问会员或付费内容。

LibriVox 的官方 API（``https://librivox.org/api/feed/audiobooks/``）公开可用，
无需密钥、登录或 Cookie。搜索结果通常只给出书籍元数据与官方页面链接，
不一定包含可直接播放的音频地址；本适配器严格遵循以下原则：

* 只有当一个字段是真正的 http(s) 音频直链（以 .mp3/.m4a/.ogg 结尾）时才把它
  作为 ``playable_url`` 并赋予 ``PLAY`` 能力；
* ``url_librivox`` 是书籍网页链接，绝不当作音频直链使用；
* 找不到直链时条目不可播放（不带 ``PLAY``），仅保留官方链接引导；
* 详情页若带回章节直链，则可把首个可播放章节的直链作为 ``playable_url``。

API 的 ``title`` 过滤是精确、区分大小写的完整标题匹配：部分关键词（如 ``pride``）
会返回 404，此时回退为按 ``offset`` 分页读取公开目录（每页 50 条），在客户端做
大小写不敏感的子串过滤，无需新增任何主机。搜索/详情项没有直链时，会读取 LibriVox
自身的 RSS（``url_rss``，位于 librivox.org）中的 ``<enclosure>`` 真实音频直链作为
播放地址；不访问 archive.org，也不构造/伪造任何 URL。

网络或解析失败一律降级为空列表/None，不影响上层聚合搜索。
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse
from xml.etree import ElementTree

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.errors import NetworkError, ParseError
from infrastructure.network import HttpClient, RequestManager
from providers.base import BaseProvider

logger = logging.getLogger(__name__)

# 公开 API 使用的显式 User-Agent（标识 MusicHub 桌面端，不含任何凭据）。
LIBRIVOX_USER_AGENT = "MusicHub/0.1 (+desktop; LibriVox-PublicDomain)"
LIBRIVOX_HEADERS = {
    "Accept": "application/json",
}

_API_URL = "https://librivox.org/api/feed/audiobooks/"

# 目录回退分页参数：API 每页 50 条，最多读取 5 页（250 本），有界避免无界请求。
_CATALOG_PAGE_SIZE = 50
_MAX_CATALOG_PAGES = 5

# 只有这些后缀才被认为是真正可直接播放的公有领域音频直链。
_PLAYABLE_SUFFIXES = (".mp3", ".m4a", ".ogg")

# 含真实音频直链的条目能力：可搜索、可取详情、可直接播放。
_ITEM_CAPABILITIES = frozenset(
    {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}
)
# 无直链的条目：可搜索/详情，但不含 PLAY（只能引导至官方页面）。
_ITEM_CAPABILITIES_NO_PLAY = frozenset(
    {Capability.SEARCH, Capability.GET_DETAIL}
)


def _to_int(value: object) -> int:
    """把秒数/序号安全转为整数，非法值返回 0。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class LibriVoxProvider(BaseProvider):
    """LibriVox 公共领域有声书适配器（合法音源，可应用内播放）。"""

    def __init__(self, request_manager: RequestManager | None = None) -> None:
        """构造提供方；未注入请求管理器时自建带显式 UA 的请求链。

        :param request_manager: 可选的共享 RequestManager；注入可传入基于
            MockTransport 的 RequestManager 用于测试。构造过程不发任何网络请求。
            公共 API 无需 client_id / 密钥 / 登录。
        """
        if request_manager is not None:
            self._manager = request_manager
        else:
            self._client = HttpClient(
                user_agent=LIBRIVOX_USER_AGENT,
                headers=LIBRIVOX_HEADERS,
            )
            self._manager = RequestManager(self._client)

    @property
    def provider_id(self) -> SourceType:
        """提供方唯一标识。"""
        return SourceType.LIBRIVOX

    @property
    def display_name(self) -> str:
        """展示名称。"""
        return "LibriVox 有声书"

    def get_capabilities(self) -> set[Capability]:
        """声明能力：搜索、详情；存在真实音频直链的条目可直接播放。"""
        return {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}

    def is_available(self) -> bool:
        """公共 API 无需凭据，构造完成即视为可用；不发网络请求。"""
        return self._manager is not None

    def search(self, keyword: str, limit: int = 20) -> list:
        """按书名搜索公共领域有声书，失败时降级为空列表。

        先尝试精确标题匹配（API 的 ``title`` 参数）；未命中（404 或错误体）时
        回退为分页读取公开目录并在客户端做大小写不敏感的子串过滤。只对最终
        返回的条目解析 RSS 音频，避免无谓的额外请求。
        """
        books = self._exact_title_books(keyword)
        if books is None:  # None 表示精确匹配未命中，需回退目录分页
            books = self._catalog_matches(keyword, limit)

        # 仅为实际返回的条目（不超过 limit）解析音频，避免全量 RSS 请求。
        selected = books[:limit]
        return [self._to_item(book) for book in selected]

    def get_detail(self, item_id: str) -> AudioItem | None:
        """按 ID 获取单本有声书详情，失败或不存在时返回 None。

        ``id`` 精确匹配可用；若响应没有直链，会读取该书 RSS（librivox.org）
        中的首个真实 ``<enclosure>`` 音频直链，并把章节信息保存到 ``extra``。
        """
        try:
            payload = self._manager.get_json(
                _API_URL,
                params={"format": "json", "id": str(item_id)},
                retries=0,
                backoff=0,
            )
            books = self._books_from(payload)
            if not books:
                return None
            return self._to_item(books[0], detail=True)
        except (NetworkError, ParseError, KeyError, TypeError) as exc:
            logger.warning("LibriVox 获取详情失败，降级为 None: %s", exc)
            return None

    def close(self) -> None:
        """关闭底层 HttpClient（通过 RequestManager 释放连接池）。"""
        close = getattr(self._manager, "close", None)
        if callable(close):
            close()

    # ------------------------------------------------------------------
    # 搜索辅助：精确匹配未命中时回退目录分页
    # ------------------------------------------------------------------
    @staticmethod
    def _is_not_found(exc: NetworkError) -> bool:
        """判断一个 NetworkError 是否为 HTTP 404（精确匹配未命中）。

        ``HttpClient.ensure_ok`` 抛出的 NetworkError 消息形如
        ``HTTP 404: Not Found``；某些传输层异常的 ``cause.response`` 也带有
        ``status_code``，故两者都检查。
        """
        if "404" in str(exc):
            return True
        cause = getattr(exc, "cause", None)
        response = getattr(cause, "response", None)
        return getattr(response, "status_code", None) == 404

    def _exact_title_books(self, keyword: str) -> list[dict] | None:
        """精确标题匹配；返回书籍列表，或 None 表示未命中需回退目录分页。

        其它网络/解析错误不在此处吞掉精确匹配语义——它们按原样降级为空列表
        （由调用方直接返回），只有 404 与错误响应体才触发目录回退。
        """
        try:
            payload = self._manager.get_json(
                _API_URL,
                params={"format": "json", "title": keyword},
                retries=0,
                backoff=0,
            )
        except NetworkError as exc:
            if self._is_not_found(exc):
                logger.debug(
                    "LibriVox 精确标题未命中（404），回退目录分页: %s", keyword
                )
                return None
            logger.warning("LibriVox 搜索失败，降级为空列表: %s", exc)
            return []
        except (ParseError, KeyError, TypeError) as exc:
            logger.warning("LibriVox 搜索失败，降级为空列表: %s", exc)
            return []

        # API 有时以 200 返回 {"error": ...} 而非 books，同样视为未命中。
        if isinstance(payload, dict) and "error" in payload and "books" not in payload:
            logger.debug(
                "LibriVox 精确标题返回错误体，回退目录分页: %s", keyword
            )
            return None
        try:
            books = self._books_from(payload)
        except (ParseError, KeyError, TypeError) as exc:
            logger.warning("LibriVox 搜索失败，降级为空列表: %s", exc)
            return []
        return books if books else None

    def _catalog_matches(self, keyword: str, limit: int) -> list[dict]:
        """按 ``offset`` 分页读取公开目录，客户端过滤标题/作者子串。

        最多读取 ``_MAX_CATALOG_PAGES`` 页（每页 50 条）；收集到至少 ``limit``
        条匹配或页耗尽即停止。任一页失败则停止回退并返回已收集结果。
        """
        needle = keyword.casefold()
        matches: list[dict] = []

        for page in range(_MAX_CATALOG_PAGES):
            offset = page * _CATALOG_PAGE_SIZE
            try:
                payload = self._manager.get_json(
                    _API_URL,
                    params={"format": "json", "offset": offset},
                    retries=0,
                    backoff=0,
                )
                books = self._books_from(payload)
            except NetworkError as exc:
                logger.warning("LibriVox 目录分页失败，停止回退: %s", exc)
                break
            except (ParseError, KeyError, TypeError) as exc:
                logger.warning("LibriVox 目录分页解析失败，停止回退: %s", exc)
                break

            for book in books:
                if self._book_matches(book, needle):
                    matches.append(book)

            if len(matches) >= limit:
                break
            if len(books) < _CATALOG_PAGE_SIZE:  # 已到目录末页
                break

        return matches

    @staticmethod
    def _book_matches(book: object, needle: str) -> bool:
        """书名或任一作者名包含 needle（已 casefold）时返回 True。"""
        if not isinstance(book, dict):
            return False
        title = str(book.get("title") or "")
        if needle in title.casefold():
            return True

        authors = book.get("authors") or []
        if isinstance(authors, list):
            for author in authors:
                if isinstance(author, dict):
                    candidate = str(author.get("name") or "")
                else:
                    candidate = str(author)
                if needle in candidate.casefold():
                    return True
        return False

    # ------------------------------------------------------------------
    # 解析辅助：集中处理"这条 URL 是否真的是可播放音频"的判断
    # ------------------------------------------------------------------
    @staticmethod
    def _require_dict(value: object, context: str) -> dict:
        """校验值为字典，否则抛 ParseError。"""
        if not isinstance(value, dict):
            raise ParseError(f"LibriVox {context}格式异常")
        return value

    @classmethod
    def _books_from(cls, payload: object) -> list:
        """从响应中安全提取 books 列表，缺失按空、异常按 ParseError 处理。"""
        data = cls._require_dict(payload, "响应")
        books = data.get("books")
        if books is None:
            return []
        if not isinstance(books, list):
            raise ParseError("LibriVox books 并非列表")
        return books

    @staticmethod
    def _is_direct_audio(url: object) -> bool:
        """判断是否为以已知音频后缀结尾的 http(s) 直链。

        ``url_librivox`` 等网页链接因路径不以音频后缀结尾会被自动排除，
        因此绝不会被误当作播放地址；本方法从不构造或猜测任何 URL。
        """
        if not isinstance(url, str) or not url:
            return False
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        return parsed.path.lower().endswith(_PLAYABLE_SUFFIXES)

    @classmethod
    def _first_audio_url(cls, book: dict) -> str | None:
        """从已知字段中返回首个真正的音频直链，找不到返回 None。

        只查看 LibriVox 响应中可能承载直链的字段，且不拼接/伪造任何地址。
        """
        for field in ("url_archive", "url_zip_file", "audio_url", "url", "url_mp3"):
            url = book.get(field)
            if cls._is_direct_audio(url):
                return url
        return None

    def _audio_url_from_rss(self, book: dict) -> str | None:
        """返回书籍的真实音频直链：优先载荷中的直链，否则读取其 RSS。

        LibriVox 自身的 RSS（``url_rss``，librivox.org）包含若干
        ``<enclosure url="…mp3">`` 公有领域音频直链。仅读取 RSS XML 文本，
        不访问 archive.org、不构造/伪造任何 URL。所有异常一律降级为 None。
        """
        # 载荷中若已有真实直链，直接用它，无需额外请求。
        direct = self._first_audio_url(book)
        if direct:
            return direct

        rss_url = book.get("url_rss")
        if not isinstance(rss_url, str) or not rss_url:
            return None

        try:
            xml_bytes = self._manager.download_bytes(rss_url, retries=0, backoff=0)
            root = ElementTree.fromstring(xml_bytes)
            for enclosure in root.iter("enclosure"):
                url = enclosure.get("url")
                if self._is_direct_audio(url):
                    return url
        except (
            NetworkError,
            ParseError,
            ElementTree.ParseError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            logger.debug("LibriVox RSS 音频解析失败 (%s): %s", rss_url, exc)
            return None
        return None

    @classmethod
    def _chapters_from(cls, book: dict) -> list[dict]:
        """把 LibriVox 章节列表归一化，保留每章的真实直链与排序。"""
        raw = book.get("chapters") or []
        if not isinstance(raw, list):
            return []
        chapters: list[dict] = []
        for chapter in raw:
            if not isinstance(chapter, dict):
                continue
            url = chapter.get("url")
            chapters.append(
                {
                    "id": str(chapter.get("id") or ""),
                    "title": str(chapter.get("title") or ""),
                    "audio_url": url if isinstance(url, str) else None,
                    "duration_ms": _to_int(chapter.get("duration")) * 1000,
                    "order": _to_int(
                        chapter.get("section_number", chapter.get("order"))
                    ),
                }
            )
        return chapters

    def _to_item(self, book: dict, *, detail: bool = False) -> AudioItem:
        """把一本有声书的原始字典归一化为统一条目。"""
        book = self._require_dict(book, "书籍条目")
        book_id = str(book.get("id") or "")
        title = str(book.get("title") or "")

        authors_raw = book.get("authors") or []
        authors: list[str] = []
        if isinstance(authors_raw, list):
            for author in authors_raw:
                if isinstance(author, dict) and author.get("name"):
                    authors.append(str(author["name"]))
        artist = ", ".join(authors)

        cover = book.get("cover_url")
        cover_url = cover if isinstance(cover, str) and cover else None

        official = book.get("url_librivox")
        official_url = official if isinstance(official, str) and official else None

        extra: dict = {
            "authors": authors,
            "description": book.get("description") or "",
            "url_librivox": official_url,
        }

        rss_url = book.get("url_rss")
        if isinstance(rss_url, str) and rss_url:
            extra["url_rss"] = rss_url

        # 优先载荷直链，否则读取 LibriVox 自身 RSS 中的真实音频直链。
        audio_url = self._audio_url_from_rss(book)
        if detail:
            chapters = self._chapters_from(book)
            extra["chapters"] = chapters
            if not audio_url:
                for chapter in chapters:
                    if self._is_direct_audio(chapter.get("audio_url")):
                        audio_url = chapter["audio_url"]
                        break

        capabilities = (
            set(_ITEM_CAPABILITIES)
            if audio_url
            else set(_ITEM_CAPABILITIES_NO_PLAY)
        )

        return self._make_item(
            item_id=book_id,
            title=title,
            source=SourceType.LIBRIVOX,
            content_type=ContentType.AUDIOBOOK,
            artist=artist,
            album="",
            cover_url=cover_url,
            duration_ms=_to_int(book.get("totaltimesecs")) * 1000,
            playable_url=audio_url,
            official_url=official_url,
            capabilities=capabilities,
            extra=extra,
        )
