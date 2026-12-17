"""QQ音乐提供方单元测试：全部使用 mock，绝不发起真实网络请求。"""

import json
import webbrowser
from urllib.parse import quote, urlparse

import httpx

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.playlist import Playlist
from infrastructure.network import HttpClient
from providers.qqmusic import QQMusicProvider
from providers.qqmusic import adapter as qq_adapter


def _path(endpoint: str) -> str:
    return urlparse(endpoint).path


def _dispatch_handler(*, search=None, detail=None, playlist=None, texts=None):
    """按请求路径返回不同 payload 的 MockTransport 处理器。"""
    texts = texts or {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["user-agent"] == qq_adapter.QQMUSIC_UA
        if path in texts:
            return httpx.Response(200, text=texts[path], request=request)
        if "client_search_cp" in path:
            payload = {} if search is None else search
        elif "fcg_play_single_song" in path:
            payload = {} if detail is None else detail
        elif "fcg_v8_playlist_cp" in path:
            payload = {} if playlist is None else playlist
        else:
            payload = {}
        return httpx.Response(200, json=payload, request=request)

    return handler


def _provider(handler) -> QQMusicProvider:
    """注入带 MockTransport 的 HttpClient，杜绝真实网络。"""
    return QQMusicProvider(HttpClient(transport=httpx.MockTransport(handler)))


def _search_payload():
    return {
        "code": 0,
        "data": {
            "song": {
                "list": [
                    {
                        "songmid": "004aM1gH2uQb7d",
                        "songname": "晴天",
                        "singer": [{"name": "周杰伦"}],
                        "albumname": "叶惠美",
                        "albummid": "000AMid",
                        "interval": 269,
                    },
                    {
                        "songid": 999,
                        "name": "稻香",
                        "singer": [{"name": "甲"}, {"name": "乙"}],
                        "album": {"name": "魔杰座", "mid": "000BMid"},
                        "interval": "223",
                    },
                ]
            }
        },
    }


# ----------------------------------------------------------------------
# 元数据与能力
# ----------------------------------------------------------------------
def test_capabilities_and_metadata():
    provider = QQMusicProvider()
    try:
        assert provider.provider_id is SourceType.QQ_MUSIC
        assert provider.display_name == "QQ音乐"
        assert provider.is_available() is True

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
    finally:
        provider.close()


# ----------------------------------------------------------------------
# Tier A：官方跳转
# ----------------------------------------------------------------------
def test_official_urls_encode_chinese_keyword():
    provider = QQMusicProvider()
    try:
        keyword = "周杰伦 晴天"
        url = provider.search_url(keyword)
        assert url.startswith("https://y.qq.com/n/ryqq/search?w=")
        assert url.endswith(quote(keyword, safe=""))
        assert "周杰伦" not in url  # 中文已被编码

        assert provider.song_url("a/b") == (
            "https://y.qq.com/n/ryqq/songDetail/a%2Fb"
        )
        assert provider.playlist_url("12 3") == (
            "https://y.qq.com/n/ryqq/playlist/12%203"
        )
    finally:
        provider.close()


def test_open_official_calls_webbrowser(monkeypatch):
    called = []

    def fake_open(url):
        called.append(url)
        return True

    monkeypatch.setattr(webbrowser, "open", fake_open)
    provider = QQMusicProvider()
    url = "https://y.qq.com/n/ryqq/songDetail/004aM1gH2uQb7d"

    assert provider.open_official(url) is True
    assert called == [url]


# ----------------------------------------------------------------------
# Tier B：搜索
# ----------------------------------------------------------------------
def test_search_parses_json_into_audio_items():
    provider = _provider(_dispatch_handler(search=_search_payload()))
    items = provider.search("晴天", limit=5)

    assert len(items) == 2
    first = items[0]
    assert first.id == "004aM1gH2uQb7d"
    assert first.title == "晴天"
    assert first.source is SourceType.QQ_MUSIC
    assert first.content_type is ContentType.MUSIC
    assert first.artist == "周杰伦"
    assert first.album == "叶惠美"
    assert first.cover_url == (
        qq_adapter._ALBUM_COVER_BASE + "000AMid.jpg"
    )
    assert first.duration_ms == 269000
    assert first.playable_url is None
    assert first.official_url == provider.song_url(first.id)
    assert Capability.PLAY not in first.capabilities
    assert first.can_play() is False
    assert first.needs_official_link() is True

    # 详情接口的字段命名也能兼容归一化。
    second = items[1]
    assert second.id == "999"
    assert second.title == "稻香"
    assert second.artist == "甲, 乙"
    assert second.album == "魔杰座"
    assert second.duration_ms == 223000


def test_search_applies_limit():
    provider = _provider(_dispatch_handler(search=_search_payload()))
    assert len(provider.search("晴天", limit=1)) == 1


def test_search_parses_jsonp_wrapper():
    text = "callback(" + json.dumps(_search_payload(), ensure_ascii=False) + ");"
    provider = _provider(
        _dispatch_handler(texts={_path(qq_adapter.SEARCH_ENDPOINT): text})
    )
    items = provider.search("晴天")
    assert items[0].title == "晴天"


def test_search_degrades_gracefully_on_network_error():
    def handler(request):
        raise httpx.ConnectError("网络不可达", request=request)

    provider = _provider(handler)
    assert provider.search("晴天") == []


def test_search_degrades_gracefully_on_parse_error():
    provider = _provider(
        _dispatch_handler(
            texts={_path(qq_adapter.SEARCH_ENDPOINT): "not-json"}
        )
    )
    assert provider.search("晴天") == []


def test_tier_a_still_works_when_tier_b_fails(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("网络不可达", request=request)

    called = []
    monkeypatch.setattr(webbrowser, "open", lambda url: called.append(url) or True)
    provider = _provider(handler)

    assert provider.search("晴天") == []
    assert provider.open_official(provider.search_url("晴天")) is True
    assert called == ["https://y.qq.com/n/ryqq/search?w=%E6%99%B4%E5%A4%A9"]


# ----------------------------------------------------------------------
# Tier B：详情与歌单
# ----------------------------------------------------------------------
def test_get_detail_parses_song_info():
    payload = {
        "code": 0,
        "data": [
            {
                "mid": "song-mid-1",
                "name": "歌曲详情",
                "singer": [{"name": "歌手甲"}],
                "album": {"name": "专辑甲", "mid": "album-1"},
                "interval": 200,
            }
        ],
    }
    provider = _provider(_dispatch_handler(detail=payload))
    item = provider.get_detail("song-mid-1")

    assert item is not None
    assert item.id == "song-mid-1"
    assert item.title == "歌曲详情"
    assert item.artist == "歌手甲"
    assert item.album == "专辑甲"
    assert item.duration_ms == 200000
    assert item.official_url == provider.song_url("song-mid-1")
    assert Capability.PLAY not in item.capabilities


def test_get_detail_returns_none_for_missing_or_error():
    provider = _provider(_dispatch_handler(detail={"code": 0, "data": None}))
    assert provider.get_detail("none") is None

    def handler(request):
        raise httpx.ConnectError("网络不可达", request=request)

    assert _provider(handler).get_detail("x") is None


def test_get_playlist_parses_public_info():
    payload = {
        "code": 0,
        "data": {
            "cdlist": [
                {
                    "dissid": "12345",
                    "dissname": "我喜欢的音乐",
                    "desc": "公开歌单描述",
                    "logo": "https://y.qq.com/music/photo_new/cover.jpg",
                    "songlist": [{"songmid": "m1"}, {"songmid": "m2"}],
                }
            ]
        },
    }
    provider = _provider(_dispatch_handler(playlist=payload))
    playlist = provider.get_playlist("12345")

    assert isinstance(playlist, Playlist)
    assert playlist.id == "12345"
    assert playlist.title == "我喜欢的音乐"
    assert playlist.description == "公开歌单描述"
    assert playlist.cover_url == "https://y.qq.com/music/photo_new/cover.jpg"
    assert playlist.item_ids == ["m1", "m2"]
    assert provider.playlist_url("12345").endswith("/12345")


def test_get_playlist_returns_none_on_error():
    provider = _provider(_dispatch_handler(playlist={"code": 0, "data": {}}))
    assert provider.get_playlist("12345") is None

    def handler(request):
        raise httpx.ConnectError("网络不可达", request=request)

    assert _provider(handler).get_playlist("12345") is None
