"""网络连通性检测：默认做一次轻量 TCP 连接，不依赖任何公共 HTTP 端点。"""

import logging
import socket
from collections.abc import Callable

logger = logging.getLogger(__name__)

DEFAULT_HOST = "1.1.1.1"
DEFAULT_PORT = 53
DEFAULT_TIMEOUT = 1.0


class NetworkMonitor:
    """判断当前是否联网；检测方式可注入以便测试时不触网。"""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """构造检测器。

        :param host: 默认检测目标主机（公共 DNS）。
        :param port: 默认检测端口（DNS 端口，通常可达）。
        :param timeout: 连接超时秒数，保持较短以免阻塞界面。
        """
        self.host = host
        self.port = port
        self.timeout = timeout

    def _default_checker(self) -> bool:
        """尝试建立一次 TCP 连接，成功即认为在线。"""
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout):
                return True
        except OSError as exc:
            logger.debug("网络连通性检测失败: %s", exc)
            return False

    def is_online(self, checker: Callable[[], bool] | None = None) -> bool:
        """返回是否在线；checker 为 None 时使用默认 TCP 检测。"""
        check = checker if checker is not None else self._default_checker
        try:
            return bool(check())
        except Exception as exc:  # 注入的 checker 异常视为离线
            logger.debug("网络连通性检测异常: %s", exc)
            return False
