"""MusicHub 异常层次结构。

所有业务异常都继承自 :class:`MusicHubError`，上层可统一捕获；
每个异常都支持可选的 ``message`` 与 ``cause``（原始异常）。
"""


class MusicHubError(Exception):
    """MusicHub 所有业务异常的基类。"""

    def __init__(self, message: str = "", cause: BaseException | None = None):
        super().__init__(message)
        self.message = message
        self.cause = cause


class ConfigurationError(MusicHubError):
    """配置缺失或非法。"""


class NetworkError(MusicHubError):
    """网络请求失败。"""


class ProviderError(MusicHubError):
    """内容提供方相关错误。"""


class ProviderNotAvailableError(ProviderError):
    """请求的提供方当前不可用。"""


class NotSupportedError(MusicHubError):
    """请求的能力或操作不被支持。"""


class ParseError(MusicHubError):
    """数据解析失败。"""


class PlaybackError(MusicHubError):
    """播放过程出错。"""


class StorageError(MusicHubError):
    """持久化存储读写失败。"""


class ValidationError(MusicHubError):
    """输入数据校验失败。"""
