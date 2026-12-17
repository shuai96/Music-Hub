"""Jamendo 提供方单元测试：全部走 MockTransport / 注入的假 RequestManager，绝不发起真实网络请求。"""

import httpx

from core.domain.enums import Capability, ContentType, SourceType
from infrastructure.network import HttpClient, RequestManager
from providers.jamendo import JamendoProvider
from providers.jamendo.adapter import JAMENDO_USER_AGENT, _TRACKS_ENDPOINT


TRACK = {
    "id": 12345,
    "name": "测试歌曲",
    "artist_name": "测试艺术家",
    "album_name": "测试专辑",
    "image": "https://cover.example.com/12345.jpg",
    "duration": 200,
    "stream": "https://stream.example.com/12345.mp3",
    "license": "cc-by-sa",
}


def _make_provider(handler, client_id="demo"):
    """用 MockTransport 构造走完整 HttpClient/RequestManager 栈的提供方。"""
    client = HttpClient(
        transport=httpx.MockTransport(handler),
        user_agent=JAMENDO_USER_AGENT,
    )
    manager = RequestManager(client)
    return JamendoProvider(client_id=client_id, request_manager=manager)


def test_capabilities_allow_play_but_no_download_or_official_link():
    caps = JamendoProvider().get_capabilities()

    assert caps == {Capability.SEARCH, Capability.GET_DETAIL, Capability.PLAY}
    assert Capability.PLAY in caps
    assert Capability.DOWNLOAD not in caps
    assert Capability.OFFICIAL_LINK not in caps
    assert Capability.GET_PLAYLIST not in caps
    assert JamendoProvider().supports(Capability.PLAY)
    assert not JamendoProvider().supports(Capability.GET_PLAYLIST)


def test_identity_and_is_available_without_network():
    provider = JamendoProvider("demo")
    assert provider.provider_id == SourceType.JAMENDO
    assert provider.display_name == "Jamendo 音乐"
    assert provider.is_available() is True

    # 无 client id 时不可用，且构造/检查都不发网络请求。
    assert JamendoProvider("").is_available() is False
    assert JamendoProvider().is_available() is False


def test_search_parses_json_into_playable_audio_items():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v3.0/tracks/"
        assert request.headers.get("user-agent") == JAMENDO_USER_AGENT
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"results": [TRACK]}, request=request)

    items = _make_provider(handler).search("关键词", limit=5)

    assert seen["client_id"] == "demo"
    assert seen["format"] == "json"
    assert seen["search"] == "关键词"
    assert seen["limit"] == "5"
    assert seen["order"] == "popularity"
    assert seen["include"] == "musicinfo"

    assert len(items) == 1
    item = items[0]
    assert item.id == "12345"
    assert item.title == "测试歌曲"
    assert item.source == SourceType.JAMENDO
    assert item.content_type == ContentType.MUSIC
    assert item.artist == "测试艺术家"
    assert item.album == "测试专辑"
    assert item.cover_url == "https://cover.example.com/12345.jpg"
    assert item.duration_ms == 200000
    assert item.playable_url == "https://stream.example.com/12345.mp3"
    assert item.playable_url.startswith("https://")
    assert item.official_url is None
    assert item.extra["license"] == "cc-by-sa"
    assert item.extra["headers"] == {}
    assert Capability.PLAY in item.capabilities
    assert Capability.DOWNLOAD not in item.capabilities
    assert Capability.OFFICIAL_LINK not in item.capabilities
    assert Capability.GET_PLAYLIST not in item.capabilities
    assert item.can_play() is True


def test_search_falls_back_to_audio_field_and_handles_missing_optional_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        raw = {
            "id": 7,
            "name": "仅有 audio",
            "audio": "https://stream.example.com/7.mp3",
        }
        return httpx.Response(200, json={"results": [raw]}, request=request)

    item = _make_provider(handler).search("x")[0]
    assert item.playable_url == "https://stream.example.com/7.mp3"
    assert item.artist == ""
    assert item.album == ""
    assert item.cover_url is None
    assert item.duration_ms == 0
    assert item.extra["license"] is None
    assert item.can_play() is True


def test_get_detail_parses_first_result():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"results": [TRACK]}, request=request)

    item = _make_provider(handler).get_detail("12345")

    assert seen["id"] == "12345"
    assert "search" not in seen
    assert item is not None
    assert item.id == "12345"
    assert item.title == "测试歌曲"
    assert item.can_play() is True

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": []}, request=request)

    assert _make_provider(empty).get_detail("missing") is None


def test_get_charts_uses_popularity_without_keyword():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        second = dict(TRACK, id=678, name="第二首")
        return httpx.Response(200, json={"results": [TRACK, second]}, request=request)

    items = _make_provider(handler).get_charts(limit=3)

    assert "search" not in seen
    assert seen["order"] == "popularity"
    assert seen["limit"] == "3"
    assert len(items) == 2
    assert [item.id for item in items] == ["12345", "678"]
    assert all(item.can_play() for item in items)


def test_search_degrades_to_empty_on_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    assert _make_provider(handler).search("任意") == []


def test_search_degrades_to_empty_on_parse_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json", request=request)

    assert _make_provider(handler).search("任意") == []


def test_search_degrades_to_empty_on_malformed_results():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": "不是列表"}, request=request)

    assert _make_provider(handler).search("任意") == []


def test_get_detail_degrades_to_none_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    assert _make_provider(handler).get_detail("12345") is None


def test_get_charts_degrades_to_empty_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"}, request=request)

    assert _make_provider(handler).get_charts() == []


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
    provider = JamendoProvider("demo", request_manager=manager)

    provider.close()

    assert manager._client.closed is True


def test_close_falls_back_to_manager_when_no_client_attribute():
    manager = _SpyManager(with_client=False)
    provider = JamendoProvider("demo", request_manager=manager)

    provider.close()

    assert manager.manager_closed is True


def test_endpoint_is_official_jamendo_api():
    assert _TRACKS_ENDPOINT == "https://api.jamendo.com/v3.0/tracks/"
