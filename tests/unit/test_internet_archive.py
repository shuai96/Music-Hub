"""Internet Archive 提供方单元测试：全部走 MockTransport / 注入的请求管理器，绝不发真实网络请求。"""

from urllib.parse import quote

import httpx

from core.domain.enums import Capability, ContentType, SourceType
from infrastructure.network import HttpClient, RequestManager
from providers.internet_archive import InternetArchiveProvider
from providers.internet_archive.adapter import (
    _IA_USER_AGENT,
    _METADATA_ENDPOINT,
    _SEARCH_ENDPOINT,
)


def _doc(identifier, title, creator, **extra):
    d = {
        "identifier": identifier,
        "title": title,
        "creator": creator,
        "mediatype": "audio",
        "year": "2001",
    }
    d.update(extra)
    return d


def _meta_payload(files, **fields):
    meta = {"identifier": fields.pop("identifier", "id1"), "title": fields.pop("title", "标题")}
    meta.update(fields)
    return {"files": files, "metadata": meta}


def _routing_handler(
    search_docs=None,
    metadata=None,
    *,
    seen=None,
    search_status=200,
    metadata_status=200,
    search_json=None,
):
    """按路径路由到 advancedsearch / metadata，模拟 archive.org 两个公开接口。"""
    metadata = metadata or {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/advancedsearch.php":
            if seen is not None:
                seen["search_params"] = request.url.params
                seen["search_agent"] = request.headers.get("user-agent")
            if search_status != 200:
                return httpx.Response(search_status, request=request)
            body = search_json
            if body is None:
                docs = search_docs or []
                body = {"response": {"docs": docs, "numFound": len(docs)}}
            return httpx.Response(200, json=body, request=request)

        if path.startswith("/metadata/"):
            ident = path[len("/metadata/"):]
            if seen is not None:
                seen.setdefault("metadata_ids", []).append(ident)
            if metadata_status != 200:
                return httpx.Response(metadata_status, request=request)
            return httpx.Response(200, json=metadata.get(ident, {"files": []}), request=request)

        raise AssertionError(f"意外的请求路径: {path}")

    return handler


def _make_provider(handler):
    """用 MockTransport 构造走完整 HttpClient/RequestManager 栈的提供方。"""
    client = HttpClient(transport=httpx.MockTransport(handler), user_agent=_IA_USER_AGENT)
    return InternetArchiveProvider(request_manager=RequestManager(client))


def test_identity_capabilities_and_availability_without_network():
    provider = InternetArchiveProvider()

    assert provider.provider_id == SourceType.INTERNET_ARCHIVE
    assert provider.provider_id.value == "internet_archive"
    assert provider.display_name == "Internet Archive 开放音频"
    assert provider.get_capabilities() == {
        Capability.SEARCH,
        Capability.GET_DETAIL,
        Capability.PLAY,
    }
    assert Capability.PLAY in provider.get_capabilities()
    assert Capability.DOWNLOAD not in provider.get_capabilities()
    assert Capability.OFFICIAL_LINK not in provider.get_capabilities()
    assert Capability.GET_PLAYLIST not in provider.get_capabilities()
    assert provider.supports(Capability.PLAY)
    assert not provider.supports(Capability.DOWNLOAD)
    # 公共 API 无需凭据；构造与检查都不发网络请求。
    assert provider.is_available() is True


def test_search_params_and_playable_item_with_creator_list():
    seen = {}
    docs = [_doc("song01", "开放音乐", ["作者甲", "作者乙"], license="cc-by")]
    files = [
        {"name": "track.ogg", "format": "Ogg Vorbis"},
        {"name": "track.mp3", "format": "VBR MP3"},
    ]
    meta = _meta_payload(files, identifier="song01", title="开放音乐", license="cc-by")
    handler = _routing_handler(search_docs=docs, metadata={"song01": meta}, seen=seen)

    items = _make_provider(handler).search("关键词", limit=5)

    params = seen["search_params"]
    assert seen["search_agent"] == _IA_USER_AGENT
    assert params.get("q") == "mediatype:audio AND (关键词)"
    assert params.get("rows") == "5"
    assert params.get("page") == "1"
    assert params.get("output") == "json"
    assert params.get_list("fl[]") == ["identifier", "title", "creator", "mediatype", "year"]
    assert seen["metadata_ids"] == ["song01"]

    assert len(items) == 1
    item = items[0]
    assert item.id == "song01"
    assert item.title == "开放音乐"
    assert item.source == SourceType.INTERNET_ARCHIVE
    assert item.content_type == ContentType.MUSIC
    assert item.artist == "作者甲, 作者乙"
    assert item.cover_url == "https://archive.org/services/img/song01"
    assert item.official_url == "https://archive.org/details/song01"
    # 优先 .mp3，且直链来自 metadata 中真实存在的文件名。
    assert item.playable_url == "https://archive.org/download/song01/track.mp3"
    assert item.extra["identifier"] == "song01"
    assert item.extra["license"] == "cc-by"
    assert Capability.PLAY in item.capabilities
    assert Capability.DOWNLOAD not in item.capabilities
    assert item.can_play() is True


def test_search_creator_as_string_and_no_license():
    docs = [_doc("s2", "歌曲", "单一作者")]
    handler = _routing_handler(
        search_docs=docs,
        metadata={"s2": _meta_payload([{"name": "a.mp3"}])},
    )

    item = _make_provider(handler).search("x")[0]

    assert item.artist == "单一作者"
    assert item.extra == {"identifier": "s2"}
    assert item.can_play() is True


def test_search_urlencodes_filename_in_playable_url():
    name = "01 测试 track #1.mp3"
    docs = [_doc("id-1", "t", "a")]
    meta = _meta_payload([{"name": name}])
    handler = _routing_handler(search_docs=docs, metadata={"id-1": meta})

    item = _make_provider(handler).search("x")[0]

    assert item.playable_url == (
        f"https://archive.org/download/id-1/{quote(name, safe='')}"
    )
    assert "%20" in item.playable_url
    assert "#" not in item.playable_url


def test_search_link_only_when_no_audio_file():
    docs = [_doc("noaudio", "只有元数据", "作者")]
    meta = _meta_payload([{"name": "cover.jpg", "format": "JPEG"}, {"name": "readme.txt"}])
    handler = _routing_handler(search_docs=docs, metadata={"noaudio": meta})

    items = _make_provider(handler).search("x")

    assert len(items) == 1
    item = items[0]
    assert item.playable_url is None
    assert item.can_play() is False
    assert Capability.PLAY not in item.capabilities
    assert item.official_url == "https://archive.org/details/noaudio"
    assert item.cover_url == "https://archive.org/services/img/noaudio"


def test_search_single_item_metadata_failure_keeps_item_link_only():
    docs = [_doc("good", "可播放", "作者"), _doc("broken", "元数据失败", "作者")]
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/advancedsearch.php":
            return httpx.Response(
                200,
                json={"response": {"docs": docs, "numFound": 2}},
                request=request,
            )
        if path.startswith("/metadata/"):
            ident = path[len("/metadata/"):]
            seen.setdefault("ids", []).append(ident)
            if ident == "broken":
                return httpx.Response(500, json={"error": "boom"}, request=request)
            return httpx.Response(
                200,
                json=_meta_payload([{"name": "ok.mp3"}]),
                request=request,
            )
        raise AssertionError(path)

    items = _make_provider(handler).search("x")

    assert len(items) == 2
    assert [item.id for item in items] == ["good", "broken"]
    assert items[0].playable_url == "https://archive.org/download/good/ok.mp3"
    assert items[0].can_play() is True
    assert items[1].playable_url is None
    assert items[1].can_play() is False
    assert items[1].official_url == "https://archive.org/details/broken"


def test_search_degrades_to_empty_on_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    assert _make_provider(handler).search("任意") == []


def test_search_degrades_to_empty_on_parse_error():
    handler = _routing_handler(search_json="not-json")
    assert _make_provider(handler).search("任意") == []


def test_search_degrades_to_empty_on_malformed_docs():
    handler = _routing_handler(search_json={"response": {"docs": "不是列表"}})
    assert _make_provider(handler).search("任意") == []


def test_get_detail_builds_playable_item_from_metadata():
    seen = {}
    meta = _meta_payload(
        [{"name": "book.mp3"}, {"name": "front.jpg"}],
        identifier="detail01",
        title="详情标题",
        creator=["讲述者"],
        license="public domain",
    )
    handler = _routing_handler(metadata={"detail01": meta}, seen=seen)

    item = _make_provider(handler).get_detail("detail01")

    assert seen["metadata_ids"] == ["detail01"]
    assert item is not None
    assert item.id == "detail01"
    assert item.title == "详情标题"
    assert item.artist == "讲述者"
    assert item.source == SourceType.INTERNET_ARCHIVE
    assert item.playable_url == "https://archive.org/download/detail01/book.mp3"
    assert item.official_url == "https://archive.org/details/detail01"
    assert item.extra["identifier"] == "detail01"
    assert item.extra["license"] == "public domain"
    assert item.can_play() is True


def test_get_detail_returns_none_when_metadata_absent():
    handler = _routing_handler(metadata={"gone": {"files": []}})
    assert _make_provider(handler).get_detail("gone") is None


def test_get_detail_degrades_to_none_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("模拟超时", request=request)

    assert _make_provider(handler).get_detail("x") is None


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
    provider = InternetArchiveProvider(request_manager=manager)

    provider.close()

    assert manager._client.closed is True


def test_close_falls_back_to_manager_when_no_client_attribute():
    manager = _SpyManager(with_client=False)
    provider = InternetArchiveProvider(request_manager=manager)

    provider.close()

    assert manager.manager_closed is True


def test_endpoints_are_official_archive_org_urls():
    assert _SEARCH_ENDPOINT == "https://archive.org/advancedsearch.php"
    assert _METADATA_ENDPOINT == "https://archive.org/metadata/"
