"""共享 HTTP 客户端：封装 ``httpx.Client``，统一异常映射、超时与生命周期。

本模块只做传输层封装，不主动调用 ``raise_for_status``；是否需要把 4xx/5xx
当作错误由调用方通过 :meth:`HttpClient.ensure_ok` 决定。
"""

import logging
from typing import Any

import httpx

from core.errors import NetworkError

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "MusicHub/0.1 (+desktop)"


def _default_timeout() -> httpx.Timeout:
    """返回各阶段都设有上限的默认超时配置，避免请求无限等待。"""
    return httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)


class HttpClient:
    """线程安全的底层 HTTP 客户端，负责把 httpx 异常归一为 NetworkError。"""

    def __init__(
        self,
        timeout: httpx.Timeout | float | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
        headers: dict[str, str] | None = None,
        **client_kwargs: Any,
    ) -> None:
        """构造客户端。

        :param timeout: 超时配置；None 时使用各阶段有上限的默认值。
        :param user_agent: User-Agent 头，默认标识 MusicHub 桌面端。
        :param headers: 额外的默认请求头，可覆盖内置默认值。
        :param client_kwargs: 透传给 ``httpx.Client`` 的其它参数（如 transport）。
        """
        if timeout is None:
            timeout = _default_timeout()

        default_headers = {
            "User-Agent": user_agent,
            "Accept": "*/*",
        }
        if headers:
            default_headers.update(headers)

        self._client = httpx.Client(
            timeout=timeout,
            headers=default_headers,
            **client_kwargs,
        )

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """发送任意方法的请求，并把 httpx 异常映射为 NetworkError。"""
        try:
            return self._client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise NetworkError(f"请求超时: {method} {url}", cause=exc) from exc
        except httpx.RequestError as exc:
            raise NetworkError(f"请求失败: {method} {url}: {exc}", cause=exc) from exc
        except httpx.HTTPError as exc:
            raise NetworkError(f"HTTP 错误: {method} {url}: {exc}", cause=exc) from exc

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        """发送 GET 请求。"""
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        """发送 POST 请求。"""
        return self.request("POST", url, **kwargs)

    @staticmethod
    def ensure_ok(response: httpx.Response) -> httpx.Response:
        """若响应为 4xx/5xx 则抛出带状态码的 NetworkError，否则原样返回。"""
        if response.status_code >= 400:
            raise NetworkError(
                f"HTTP {response.status_code}: {response.reason_phrase}",
            )
        return response

    def close(self) -> None:
        """关闭底层连接池。"""
        self._client.close()

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
