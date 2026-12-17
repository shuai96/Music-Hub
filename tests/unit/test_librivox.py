"""LibriVox 提供方单元测试：全部使用 MockTransport，绝不发起真实网络请求。"""

import logging

import httpx

from core.domain.enums import Capability, ContentType, SourceType
from infrastructure.network import HttpClient, RequestManager
from providers.librivox import LibriVoxProvider
from providers.librivox.adapter import LIBRIVOX_USER_AGENT

_API_PATH = "/api/feed/audiobooks/"
_RSS_AUDIO_URL = "https://librivox.org/download/ch1_64kb.mp3"
_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>Test Book</title>
  <item>
    <title>Chapter 1</title>
    <enclosure url="https://librivox.org/download/ch1_64kb.mp3"
               length="123" type="audio/mpeg"/>
  </item>
</channel></rss>
"""


def _provider(handler) -> LibriVoxProvider:
    """注入带 MockTransport 的 RequestManager，杜绝真实网络。"""
    client = HttpClient(
        user_agent=LIBRIVOX_USER_AGENT,
        transport=httpx.MockTransport(handler),
    )
    return LibriVoxProvider(request_manager=RequestManager(client))


def _book(**overrides) -> dict:
    book = {
        "id": 101,
        "title": "Pride and Prejudice",
        "authors": [{"name": "Jane Austen"}],
        "cover_url": "https://archive.org/cover.jpg",
        "totaltimesecs": 3600,
        "description": "A classic novel.",
        "url_librivox": "https://librivox.org/pride-and-prejudice/",
    }
    book.update(overrides)
    return book


def _catalog(total: int = 120) -> list[dict]:
    """构造用于回退测试的有界目录，含大小写混合的匹配项。"""
    books = [
        _book(id=i, title=f"Book {i}", authors=[{"name": f"Author {i}"}])
        for i in range(total)
    ]
    # 第 0 页两个不区分大小写的标题匹配，均带真实 RSS 音频。
    books[5] = _book(
        id=5,
        title="Pride and Prejudice",
        authors=[{"name": "Jane Austen"}],
        url_rss="https://librivox.org/rss/5",
    )
    books[10] = _book(
        id=10,
        title="PRIDE and Prejudice",
        authors=[{"name": "Other Author"}],
        url_rss="https://librivox.org/rss/10",
    )
    # 第 1 页的匹配项没有 RSS，须保持仅链接。
    books[70] = _book(id=70, title="Sense and Pride", authors=[{"name": "Austen"}])
    return books


def _rss_routing_handler(request: httpx.Request, books: list[dict]) -> httpx.Response:
    """通用路由：API 精确匹配/目录分页 + librivox.org RSS XML。"""
    params = request.url.params
    if request.url.path == _API_PATH:
        if "title" in params:
            # 真实 API：title 是精确、区分大小写的完整标题匹配。
            if params["title"].casefold() == "pride and prejudice":
                return httpx.Response(200, json={"books": [_book()]}, request=request)
            return httpx.Response(
                404, json={"error": "Audiobooks could not be found"}, request=request
            )
        offset = int(params.get("offset", 0))
        return httpx.Response(
            200, json={"books": books[offset : offset + 50]}, request=request
        )
    if request.url.path.startswith("/rss/"):
        return httpx.Response(200, text=_RSS_XML, request=request)
    return httpx.Response(404, request=request)


# ----------------------------------------------------------------------
# 元数据、能力与生命周期
# ----------------------------------------------------------------------
def test_identity_capabilities_and_availability():
    provider = LibriVoxProvider()
    try:
        assert provider.provider_id is SourceType.LIBRIVOX
        assert provider.display_name == "LibriVox 有声书"
        assert provider.is_available() is True

        caps = provider.get_capabilities()
        assert caps == {
            Capability.SEARCH,
            Capability.GET_DETAIL,
            Capability.PLAY,
        }
        assert Capability.GET_PLAYLIST not in caps
        assert Capability.DOWNLOAD not in caps
        assert Capability.OFFICIAL_LINK not in caps
        assert provider.supports(Capability.PLAY)
    finally:
        provider.close()


def test_close_closes_underlying_manager():
    class FakeManager:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    manager = FakeManager()
    provider = LibriVoxProvider(request_manager=manager)
    provider.close()
    assert manager.closed is True


# ----------------------------------------------------------------------
# 音频直链判定：只认真正的 http(s) 音频后缀
# ----------------------------------------------------------------------
def test_first_audio_url_only_accepts_direct_audio():
    assert (
        LibriVoxProvider._first_audio_url(
            {
                "url_librivox": "https://librivox.org/book/",
                "url_archive": "https://archive.org/book_64kb.zip",
            }
        )
        is None
    )
    mp3 = "https://archive.org/download/book/book_64kb.mp3"
    assert LibriVoxProvider._first_audio_url({"url_archive": mp3}) == mp3
    assert (
        LibriVoxProvider._first_audio_url({"url_archive": "ftp://host/book.mp3"})
        is None
    )


# ----------------------------------------------------------------------
# 搜索：精确匹配
# ----------------------------------------------------------------------
def test_search_parses_metadata_without_playable_audio():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == _API_PATH
        assert request.headers["user-agent"] == LIBRIVOX_USER_AGENT
        seen.update(request.url.params)
        return httpx.Response(200, json={"books": [_book()]}, request=request)

    provider = _provider(handler)
    try:
        items = provider.search("Pride", limit=5)
    finally:
        provider.close()

    assert seen["format"] == "json"
    assert seen["title"] == "Pride"

    assert len(items) == 1
    item = items[0]
    assert item.id == "101"
    assert item.title == "Pride and Prejudice"
    assert item.source is SourceType.LIBRIVOX
    assert item.content_type is ContentType.AUDIOBOOK
    assert item.artist == "Jane Austen"
    assert item.album == ""
    assert item.cover_url == "https://archive.org/cover.jpg"
    assert item.duration_ms == 3_600_000
    assert item.playable_url is None
    assert item.official_url == "https://librivox.org/pride-and-prejudice/"

    assert item.extra["authors"] == ["Jane Austen"]
    assert item.extra["description"] == "A classic novel."
    assert item.extra["url_librivox"] == item.official_url

    assert item.capabilities == {Capability.SEARCH, Capability.GET_DETAIL}
    assert Capability.PLAY not in item.capabilities
    assert item.can_play() is False
    assert item.needs_official_link() is True


def test_search_joins_authors_and_rejects_web_archive_url():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "books": [
                    _book(
                        authors=[{"name": "甲"}, {"name": "乙"}],
                        url_archive="https://librivox.org/some-page/",
                    )
                ]
            },
            request=request,
        )

    provider = _provider(handler)
    try:
        item = provider.search("x")[0]
    finally:
        provider.close()

    assert item.artist == "甲, 乙"
    assert item.playable_url is None
    assert item.can_play() is False


def test_search_item_with_direct_mp3_is_playable():
    mp3 = "https://archive.org/download/book/book_64kb.mp3"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"books": [_book(url_archive=mp3)]}, request=request
        )

    provider = _provider(handler)
    try:
        item = provider.search("Pride")[0]
    finally:
        provider.close()

    assert item.playable_url == mp3
    assert Capability.PLAY in item.capabilities
    assert item.can_play() is True
    assert item.needs_official_link() is False


def test_search_applies_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"books": [_book(id=i, title=f"book-{i}") for i in range(3)]},
            request=request,
        )

    provider = _provider(handler)
    try:
        assert len(provider.search("x", limit=2)) == 2
    finally:
        provider.close()


# ----------------------------------------------------------------------
# 搜索：404 回退目录分页 + 大小写不敏感过滤 + RSS 音频
# ----------------------------------------------------------------------
def test_partial_keyword_404_falls_back_to_catalog_and_filters(caplog):
    with caplog.at_level(logging.DEBUG, logger="providers.librivox.adapter"):
        requests = []
        catalog = _catalog()

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return _rss_routing_handler(request, catalog)

        provider = _provider(handler)
        try:
            items = provider.search("pride", limit=20)
        finally:
            provider.close()

    # 精确标题请求收到 404，随后按 offset 分页（0/50/100），末页不足 50 即停止。
    assert requests[0].url.params["title"] == "pride"
    offsets = [
        r.url.params["offset"] for r in requests if "offset" in r.url.params
    ]
    assert offsets == ["0", "50", "100"]
    # 只访问 librivox.org，绝不触碰 archive.org。
    assert {r.url.host for r in requests} == {"librivox.org"}

    # 大小写不敏感子串过滤命中 3 本（标题含 pride）。
    assert len(items) == 3
    assert {item.id for item in items} == {"5", "10", "70"}
    for item in items:
        assert "pride" in item.title.casefold()

    by_id = {item.id: item for item in items}
    # 带 RSS enclosure 的条目变为可播放，且保存真实直链与 RSS 地址。
    for book_id in ("5", "10"):
        item = by_id[book_id]
        assert item.playable_url == _RSS_AUDIO_URL
        assert Capability.PLAY in item.capabilities
        assert item.can_play() is True
        assert item.extra["url_rss"] == f"https://librivox.org/rss/{book_id}"
    # 没有 RSS/enclosure 的条目保持仅链接。
    link_only = by_id["70"]
    assert link_only.playable_url is None
    assert Capability.PLAY not in link_only.capabilities
    assert link_only.can_play() is False
    assert link_only.needs_official_link() is True

    # 预期 404 只记 debug/info，绝不产生 ERROR 级刷屏。
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors == []


def test_search_error_body_falls_back_to_catalog():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == _API_PATH and "title" in request.url.params:
            # API 有时以 200 返回错误体而非 books。
            return httpx.Response(
                200,
                json={"error": "Audiobooks could not be found"},
                request=request,
            )
        return _rss_routing_handler(request, _catalog())

    provider = _provider(handler)
    try:
        items = provider.search("pride", limit=20)
    finally:
        provider.close()

    assert len(items) == 3
    assert any(item.can_play() for item in items)


def test_search_server_error_degrades_without_catalog_fallback():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(500, text="boom", request=request)

    provider = _provider(handler)
    try:
        assert provider.search("pride") == []
    finally:
        provider.close()

    # 非 404 网络错误直接降级，不触发目录分页（仅一次请求）。
    assert len(seen) == 1


def test_search_degrades_to_empty_on_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("网络不可达", request=request)

    provider = _provider(handler)
    try:
        assert provider.search("x") == []
    finally:
        provider.close()


def test_search_degrades_to_empty_on_parse_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json", request=request)

    provider = _provider(handler)
    try:
        assert provider.search("x") == []
    finally:
        provider.close()


# ----------------------------------------------------------------------
# 详情与章节
# ----------------------------------------------------------------------
def test_get_detail_with_playable_chapter():
    seen = {}
    mp3 = "https://archive.org/download/book/chapter02_64kb.mp3"
    detail = _book(
        chapters=[
            {
                "id": "c1",
                "title": "Chapter 1 (webpage)",
                "url": "https://librivox.org/chapter-one/",
                "duration": 120,
                "section_number": 1,
            },
            {
                "id": "c2",
                "title": "Chapter 2",
                "url": mp3,
                "duration": 180,
                "section_number": 2,
            },
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json={"books": [detail]}, request=request)

    provider = _provider(handler)
    try:
        item = provider.get_detail("101")
    finally:
        provider.close()

    assert seen["format"] == "json"
    assert seen["id"] == "101"

    assert item is not None
    assert item.playable_url == mp3
    assert Capability.PLAY in item.capabilities
    assert item.can_play() is True

    chapters = item.extra["chapters"]
    assert len(chapters) == 2
    assert chapters[0]["audio_url"] == "https://librivox.org/chapter-one/"
    assert chapters[1]["audio_url"] == mp3
    assert chapters[1]["duration_ms"] == 180_000
    assert chapters[1]["order"] == 2


def test_get_detail_without_playable_chapter_stays_unplayable():
    detail = _book(
        chapters=[
            {
                "id": "c1",
                "title": "Chapter 1",
                "url": "https://librivox.org/chapter-one/",
                "duration": 120,
            }
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"books": [detail]}, request=request)

    provider = _provider(handler)
    try:
        item = provider.get_detail("101")
    finally:
        provider.close()

    assert item is not None
    assert item.playable_url is None
    assert Capability.PLAY not in item.capabilities
    assert item.can_play() is False
    assert "chapters" in item.extra


def test_get_detail_resolves_rss_enclosure():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == _API_PATH:
            return httpx.Response(
                200,
                json={"books": [_book(id=253, url_rss="https://librivox.org/rss/253")]},
                request=request,
            )
        if request.url.path == "/rss/253":
            return httpx.Response(200, text=_RSS_XML, request=request)
        return httpx.Response(404, request=request)

    provider = _provider(handler)
    try:
        item = provider.get_detail("253")
    finally:
        provider.close()

    assert item is not None
    assert item.playable_url == _RSS_AUDIO_URL
    assert item.can_play() is True
    assert item.extra["url_rss"] == "https://librivox.org/rss/253"
    assert "chapters" in item.extra
    # 详情只读取 librivox.org 的 API 与 RSS，不访问 archive.org。
    assert {r.url.host for r in seen} == {"librivox.org"}


def test_get_detail_returns_none_for_missing_books():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"books": []}, request=request)

    provider = _provider(handler)
    try:
        assert provider.get_detail("404") is None
    finally:
        provider.close()


def test_get_detail_returns_none_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    provider = _provider(handler)
    try:
        assert provider.get_detail("101") is None
    finally:
        provider.close()
