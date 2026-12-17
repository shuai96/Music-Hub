"""请求管理层：在 HttpClient 之上提供重试、指数退避与 JSON 解码。

重试只针对网络错误（含传输层异常）和重试性 HTTP 状态码；JSON 解码失败属于
数据问题，直接抛 ParseError，不做重试。
"""

import logging
import time
from typing import Any

from core.errors import NetworkError, ParseError

from .http_client import HttpClient

logger = logging.getLogger(__name__)

# 值得重试的 HTTP 状态码：限流与常见服务端错误。
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class RequestManager:
    """基于 :class:`HttpClient` 的高层请求封装，保持同步、简单。"""

    def __init__(
        self,
        client: HttpClient | None = None,
        **client_kwargs: Any,
    ) -> None:
        """构造请求管理器。

        :param client: 已有的 HttpClient；为 None 时用 client_kwargs 新建。
        :param client_kwargs: 新建 HttpClient 时透传的参数。
        """
        self._client = client if client is not None else HttpClient(**client_kwargs)

    @staticmethod
    def _decode_json(response: Any) -> dict | list:
        """把响应解析为 JSON，失败时抛出 ParseError。"""
        try:
            return response.json()
        except ValueError as exc:
            raise ParseError(f"JSON 解析失败: {exc}", cause=exc) from exc

    def _request(
        self,
        method: str,
        url: str,
        *,
        retries: int,
        backoff: float,
        **kwargs: Any,
    ) -> Any:
        """执行带重试的请求，返回响应对象。"""
        last_error: NetworkError | None = None
        for attempt in range(retries + 1):
            response = None
            try:
                response = self._client.request(method, url, **kwargs)
                # 4xx/5xx 由 ensure_ok 统一抛 NetworkError；成功则原样返回。
                self._client.ensure_ok(response)
                return response
            except NetworkError as exc:
                last_error = exc
                # 传输层错误（response 仍为 None）与可重试状态码才重试。
                retryable = (
                    response is None
                    or response.status_code in RETRYABLE_STATUS_CODES
                )
                if attempt >= retries or not retryable:
                    raise
                delay = backoff * (2**attempt)
                logger.debug(
                    "第 %s 次请求失败（%s），%.3s 秒后重试: %s",
                    attempt + 1,
                    exc.message,
                    delay,
                    url,
                )
                if delay > 0:
                    time.sleep(delay)
        # 循环必然在 try/except 中返回或抛出，此处仅作防御性兜底。
        raise last_error  # pragma: no cover

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        retries: int = 2,
        backoff: float = 0.3,
    ) -> dict | list:
        """GET 并解析 JSON，失败时按策略重试。"""
        response = self._request(
            "GET",
            url,
            params=params,
            retries=retries,
            backoff=backoff,
        )
        return self._decode_json(response)

    def post_json(
        self,
        url: str,
        json: dict[str, Any] | list[Any] | None = None,
        retries: int = 2,
        backoff: float = 0.3,
        **kwargs: Any,
    ) -> dict | list:
        """POST 并解析 JSON，失败时按策略重试。"""
        response = self._request(
            "POST",
            url,
            json=json,
            retries=retries,
            backoff=backoff,
            **kwargs,
        )
        return self._decode_json(response)

    def download_bytes(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        retries: int = 2,
        backoff: float = 0.3,
    ) -> bytes:
        """下载原始字节内容，失败时按策略重试。"""
        response = self._request(
            "GET",
            url,
            params=params,
            retries=retries,
            backoff=backoff,
        )
        return response.content

    def close(self) -> None:
        """关闭底层 HttpClient。"""
        self._client.close()
