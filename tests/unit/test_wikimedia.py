"""Wikimedia Commons 提供方单元测试：全部走 MockTransport / 注入的假 RequestManager，绝不发起真实网络请求。"""

from urllib.parse import quote

import httpx

from core.domain.enums import Capability, ContentType, SourceType
from infrastructure.network import HttpClient, RequestManager
from providers.wikimedia import WikimediaProvider
from providers.wikimedia.adapter import (
    WIKIMEDIA_USER_AGENT,
    _API_URL,
    _COMMONS_PAGE_BASE,
)

AUDIO_URL = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Example_Song.ogg"


def _page(
    title,
    *,
    url=AUDIO_URL,
    mime="audio/ogg",
    artist='<a href="https://example.com">Example Artist</a>',
    license_name="CC BY-SA 4.0",
    size=123456,
):
    """构造一个符合 Commons imageinfo 形状的 page。"""
    return {
        "title": title,
        "imageinfo": [
            {
                "url": url,
                "mime": mime,
                "size": size,
                "extmetadata": {
                    "Artist": {"value": artist},
                    "LicenseShortName": {"value": license_name},
                },
            }
        ],
    }


PAGES = {
    "101": _page("File:Example Song.ogg"),
    "102": _page(
        "File:Picture.jpg",
        url="https://upload.wikimedia.org/wikipedia/commons/c/cd/Picture.jpg",
        mime="image/jpeg",
    ),
    "103": {"title": "File:Missing.ogg", "missing": ""},
}


def _make_provider(handler):
    """用 MockTransport 构造走完整 HttpClient/RequestManager 栈的提供方。"""
    client = HttpClient(
        transport=httpx.MockTransport(handler),
        user_agent=WIKIMEDIA_USER_AGENT,
    )
    manager = RequestManager(client)
    return WikimediaProvider(request_manager=manager)


def test_capabilities_identity_and_availability():
    provider = WikimediaProvider()
    try:
        assert provider.provider_id == SourceType.WIKIMEDIA
        assert provider.provider_id.value == "wikimedia"
        assert provider.display_name == "Wikimedia Commons 开放音频"
        assert provider.is_available() is True

        caps = provider.get_capabilities()
        assert caps == {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}
        assert Capability.PLAY in caps
        assert Capability.DOWNLOAD not in caps
        assert Capability.OFFICIAL_LINK not in caps
        assert Capability.GET_PLAYLIST not in caps
        assert provider.supports(Capability.PLAY)
        assert not provider.supports(Capability.GET_PLAYLIST)
    finally:
        provider.close()


def test_search_parses_pages_into_playable_items():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/w/api.php"
        assert request.headers.get("user-agent") == WIKIMEDIA_USER_AGENT
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"query": {"pages": PAGES}}, request=request)

    items = _make_provider(handler).search("关键词", limit=5)

    # 查询参数严格匹配公开 MediaWiki API 的既定形状。
    assert seen["action"] == "query"
    assert seen["generator"] == "search"
    assert seen["gsrsearch"] == "关键词 filetype:audio"
    assert seen["gsrnamespace"] == "6"
    assert seen["gsrlimit"] == "5"
    assert seen["prop"] == "imageinfo"
    assert seen["iiprop"] == "url|mime|size|extmetadata"
    assert seen["format"] == "json"

    # 只有带音频 imageinfo 的页面被保留（图片页与无 imageinfo 页被跳过）。
    assert len(items) == 1
    item = items[0]
    assert item.id == "File:Example Song.ogg"
    assert item.title == "Example Song.ogg"  # File: 前缀已剥离
    assert item.source == SourceType.WIKIMEDIA
    assert item.content_type == ContentType.MUSIC
    assert item.artist == "Example Artist"  # HTML 标签被剥离为纯文本
    assert item.cover_url is None
    assert item.playable_url == AUDIO_URL
    assert item.playable_url.startswith("https://")

    expected_page = "https://commons.wikimedia.org/wiki/" + quote(
        "File:Example Song.ogg".replace(" ", "_")
    )
    assert item.official_url == expected_page
    assert item.extra == {
        "pageid": "101",
        "mime": "audio/ogg",
        "license": "CC BY-SA 4.0",
    }
    assert item.capabilities == {
        Capability.SEARCH,
        Capability.GET_DETAIL,
        Capability.PLAY,
    }
    assert item.can_play() is True


def test_search_keeps_audio_by_filename_when_mime_is_missing():
    pages = {
        "1": _page(
            "File:Sound.mp3",
            url="https://upload.wikimedia.org/wikipedia/commons/e/ef/Sound.mp3",
            mime="",
        )
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"query": {"pages": pages}}, request=request)

    items = _make_provider(handler).search("sound")
    assert len(items) == 1
    assert items[0].extra["mime"] == ""
    assert items[0].can_play() is True


def test_search_plain_text_artist_when_metadata_missing():
    pages = {"1": _page("File:NoMeta.ogg", artist=None, license_name=None)}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"query": {"pages": pages}}, request=request)

    item = _make_provider(handler).search("x")[0]
    assert item.artist == ""
    assert item.extra["license"] is None


def test_get_detail_accepts_title_pageid_and_stripped_title():
    pages = {"101": _page("File:Example Song.ogg")}
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"query": {"pages": pages}}, request=request)

    provider = _make_provider(handler)

    # 完整标题走 titles=。
    item = provider.get_detail("File:Example Song.ogg")
    assert item is not None
    assert item.id == "File:Example Song.ogg"
    assert seen[-1]["titles"] == "File:Example Song.ogg"
    assert "pageids" not in seen[-1]

    # 去掉 File: 前缀的标题会被补回，仍走 titles=。
    provider.get_detail("Example Song.ogg")
    assert seen[-1]["titles"] == "File:Example Song.ogg"

    # 纯数字 id 走 pageids=。
    provider.get_detail("101")
    assert seen[-1]["pageids"] == "101"
    assert "titles" not in seen[-1]


def test_get_detail_returns_none_when_no_match():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"query": {"pages": {}}}, request=request)

    assert _make_provider(handler).get_detail("missing") is None


def test_search_degrades_to_empty_on_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    assert _make_provider(handler).search("任意") == []


def test_search_degrades_to_empty_on_parse_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json", request=request)

    assert _make_provider(handler).search("任意") == []


def test_search_degrades_to_empty_on_malformed_payload():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"query": {"pages": "不是字典"}}, request=request
        )

    assert _make_provider(handler).search("任意") == []


def test_get_detail_degrades_to_none_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    assert _make_provider(handler).get_detail("101") is None


class _SpyClient:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class _SpyManager:
    def __init__(self, with_client=True):
        self._client = _SpyClient() if with_client else None
        self.manager_closed = False

    def get_json(self, *args, **kwargs):
        raise AssertionError("close 测试不应发起请求")

    def close(self):
        self.manager_closed = True


def test_close_closes_injected_clients_http_client():
    manager = _SpyManager()
    provider = WikimediaProvider(request_manager=manager)

    provider.close()

    assert manager._client.closed is True


def test_close_falls_back_to_manager_when_no_client_attribute():
    manager = _SpyManager(with_client=False)
    provider = WikimediaProvider(request_manager=manager)

    provider.close()

    assert manager.manager_closed is True


def test_endpoint_is_official_commons_api():
    assert _API_URL == "https://commons.wikimedia.org/w/api.php"
    assert _COMMONS_PAGE_BASE == "https://commons.wikimedia.org/wiki/"
