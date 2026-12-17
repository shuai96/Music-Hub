"""网络基础设施单元测试：全部使用 mock，绝不发起真实网络请求。"""

import httpx
import pytest

import infrastructure.network.cache_manager as cache_module
import infrastructure.network.network_monitor as monitor_module
from core.errors import NetworkError, ParseError
from infrastructure.network import CacheManager, HttpClient, NetworkMonitor, RequestManager


def _timeout_handler(request: httpx.Request) -> httpx.Response:
    """模拟请求超时。"""
    raise httpx.TimeoutException("模拟超时", request=request)


def test_http_client_maps_timeout_to_network_error():
    with HttpClient(transport=httpx.MockTransport(_timeout_handler)) as client:
        with pytest.raises(NetworkError) as exc_info:
            client.get("https://example.invalid/timeout")

    # 原始异常保留在 cause 中，便于上层定位。
    assert isinstance(exc_info.value.cause, httpx.TimeoutException)
    assert "超时" in exc_info.value.message


def test_get_json_retries_on_503_then_succeeds():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(503, json={"error": "busy"}, request=request)
        return httpx.Response(200, json={"ok": True}, request=request)

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        manager = RequestManager(client)
        result = manager.get_json(
            "https://example.invalid/data", retries=2, backoff=0
        )

    assert result == {"ok": True}
    assert calls == ["/data", "/data"]


def test_get_json_raises_network_error_after_exhausting_retries():
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503, json={"error": "busy"}, request=request)

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        manager = RequestManager(client)
        with pytest.raises(NetworkError) as exc_info:
            manager.get_json("https://example.invalid/data", retries=2, backoff=0)

    # 初次请求 + 2 次重试 = 3 次调用。
    assert len(calls) == 3
    assert "503" in exc_info.value.message


def test_get_json_maps_malformed_json_to_parse_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json", request=request)

    with HttpClient(transport=httpx.MockTransport(handler)) as client:
        manager = RequestManager(client)
        with pytest.raises(ParseError):
            manager.get_json("https://example.invalid/data", retries=2, backoff=0)


class _FakeTime:
    """可控时钟，避免测试真的等待 TTL 过期。"""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


def test_cache_get_or_fetch_calls_fetcher_once_within_ttl(monkeypatch):
    fake_time = _FakeTime()
    monkeypatch.setattr(cache_module, "time", fake_time)
    cache = CacheManager()
    calls: list[int] = []

    def fetcher() -> dict:
        calls.append(len(calls) + 1)
        return {"n": len(calls)}

    assert cache.get_or_fetch("k", fetcher, ttl=10) == {"n": 1}
    fake_time.now += 5  # 仍在 TTL 内
    assert cache.get_or_fetch("k", fetcher, ttl=10) == {"n": 1}
    assert calls == [1]

    fake_time.now += 6  # 超过过期时间点
    assert cache.get_or_fetch("k", fetcher, ttl=10) == {"n": 2}
    assert calls == [1, 2]


def test_network_monitor_with_injected_checker():
    monitor = NetworkMonitor()
    assert monitor.is_online(lambda: True) is True
    assert monitor.is_online(lambda: False) is False


def test_network_monitor_default_checker_uses_socket_without_real_network(monkeypatch):
    attempts: list[tuple[tuple[str, int], float]] = []

    class _FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_create_connection(address, timeout):
        attempts.append((address, timeout))
        return _FakeConnection()

    monkeypatch.setattr(monitor_module.socket, "create_connection", fake_create_connection)
    monitor = NetworkMonitor(host="example.test", port=123, timeout=0.2)

    assert monitor.is_online() is True
    assert attempts == [(("example.test", 123), 0.2)]

    def failing_create_connection(address, timeout):
        raise OSError("unreachable")

    monkeypatch.setattr(monitor_module.socket, "create_connection", failing_create_connection)
    assert monitor.is_online() is False
