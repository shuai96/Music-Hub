"""网易云音乐提供方单元测试：全部走 MockTransport，绝不发起真实网络请求或打开浏览器。"""

from urllib.parse import parse_qs, quote

import httpx

from core.domain.enums import Capability, ContentType, SourceType
from infrastructure.network import HttpClient
from providers.netease import NeteaseProvider
from providers.netease import adapter as netease_adapter
from providers.netease.adapter import NETEASE_USER_AGENT


def test_capabilities_exclude_play_and_download():
    provider = NeteaseProvider()
    caps = provider.get_capabilities()

    assert caps == {
        Capability.OFFICIAL_LINK,
        Capability.SEARCH,
        Capability.GET_DETAIL,
        Capability.GET_PLAYLIST,
    }
    assert Capability.PLAY not in caps
    assert Capability.DOWNLOAD not in caps
    assert provider.supports(Capability.OFFICIAL_LINK)
    assert not provider.supports(Capability.PLAY)


def test_identity_and_is_available_without_network():
    provider = NeteaseProvider()
    assert provider.provider_id == SourceType.NETEASE
    assert provider.display_name == "网易云音乐"
    # 仅检查客户端已构建，不发网络请求。
    assert provider.is_available() is True


def test_official_urls_encode_chinese_keyword():
    url = NeteaseProvider.search_url("周杰伦")
    assert url.startswith("https://music.163.com/")
    assert quote("周杰伦", safe="") in url

    assert NeteaseProvider.song_url(123) == "https://music.163.com/#/song?id=123"
    assert (
        NeteaseProvider.playlist_url("456")
        == "https://music.163.com/#/playlist?id=456"
    )


def test_open_official_is_mocked(monkeypatch):
    calls = []

    def fake_open(url):
        calls.append(url)
        return True

    monkeypatch.setattr(netease_adapter.webbrowser, "open", fake_open)
    target = "https://music.163.com/#/song?id=123"

    assert NeteaseProvider.open_official(target) is True
    assert calls == [target]


def test_search_parses_json_into_readonly_audio_items():
    song = {
        "id": 12345,
        "name": "晴天",
        "artists": [{"name": "周杰伦"}],
        "album": {"name": "叶惠美", "picUrl": "https://pics/123.jpg"},
        "duration": 269000,
    }
    form_seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("user-agent") == NETEASE_USER_AGENT
        form_seen.update(parse_qs(request.content.decode("utf-8")))
        return httpx.Response(
            200, json={"result": {"songs": [song]}}, request=request
        )

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        items = NeteaseProvider(client=client).search("周杰伦", limit=5)

    assert form_seen["s"] == ["周杰伦"]
    assert form_seen["type"] == ["1"]
    assert form_seen["limit"] == ["5"]

    assert len(items) == 1
    item = items[0]
    assert item.id == "12345"
    assert item.title == "晴天"
    assert item.source == SourceType.NETEASE
    assert item.content_type == ContentType.MUSIC
    assert item.artist == "周杰伦"
    assert item.album == "叶惠美"
    assert item.cover_url == "https://pics/123.jpg"
    assert item.duration_ms == 269000
    assert item.playable_url is None
    assert item.official_url == NeteaseProvider.song_url("12345")
    assert Capability.PLAY not in item.capabilities
    assert item.needs_official_link() is True


def test_search_degrades_to_empty_on_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        assert NeteaseProvider(client=client).search("任意") == []


def test_search_degrades_to_empty_on_parse_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json", request=request)

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        assert NeteaseProvider(client=client).search("任意") == []


def test_get_detail_parses_song_and_degrades():
    detail = {
        "songs": [
            {
                "id": 999,
                "name": "稻香",
                "ar": [{"name": "周杰伦"}],
                "al": {"name": "魔杰座", "picUrl": "https://pics/999.jpg"},
                "dt": 223000,
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=detail, request=request)

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        item = NeteaseProvider(client=client).get_detail("999")

    assert item is not None
    assert item.id == "999"
    assert item.title == "稻香"
    assert item.artist == "周杰伦"
    assert item.album == "魔杰座"
    assert item.duration_ms == 223000
    assert item.playable_url is None
    assert item.official_url == NeteaseProvider.song_url("999")

    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    with HttpClient(transport=httpx.MockTransport(failing)) as client:
        assert NeteaseProvider(client=client).get_detail("999") is None


def test_get_playlist_parses_info_and_tracks_and_degrades():
    payload = {
        "result": {
            "name": "我的歌单",
            "description": "描述",
            "coverImgUrl": "https://cover.jpg",
            "tracks": [{"id": 1}, {"id": 2}],
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload, request=request)

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        playlist = NeteaseProvider(client=client).get_playlist("888")

    assert playlist is not None
    assert playlist.id == "888"
    assert playlist.title == "我的歌单"
    assert playlist.description == "描述"
    assert playlist.cover_url == "https://cover.jpg"
    assert playlist.item_ids == ["1", "2"]

    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="broken", request=request)

    with HttpClient(transport=httpx.MockTransport(failing)) as client:
        assert NeteaseProvider(client=client).get_playlist("888") is None
