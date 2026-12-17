"""播放器抽象接口（框架无关，不含 Qt 信号）。

具体实现可基于 VLC / GStreamer 等，上层 UI 通过该接口驱动播放，
不直接依赖任何 GUI 框架。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from core.domain.enums import ContentType, PlaybackState, SourceType


@dataclass
class PlaybackResource:
    """播放器可消费的播放资源。"""

    url: str
    title: str
    source: SourceType
    content_type: ContentType
    duration_ms: int = 0
    cover_url: str | None = None
    headers: dict = field(default_factory=dict)
    artist: str = ""
    id: str = ""
    extra: dict = field(default_factory=dict)


class Player(ABC):
    """播放器接口。"""

    @abstractmethod
    def play(self, resource: PlaybackResource) -> None:
        """加载并播放指定资源。"""

    @abstractmethod
    def pause(self) -> None:
        """暂停播放。"""

    @abstractmethod
    def resume(self) -> None:
        """从暂停处继续播放。"""

    @abstractmethod
    def stop(self) -> None:
        """停止播放并释放资源。"""

    @abstractmethod
    def seek(self, position_ms: int) -> None:
        """跳转到指定播放位置（毫秒）。"""

    @abstractmethod
    def set_volume(self, volume: float) -> None:
        """设置音量，取值范围 0.0 ~ 1.0。"""

    @abstractmethod
    def set_rate(self, rate: float) -> None:
        """设置播放速率，1.0 为正常速度。"""

    @abstractmethod
    def get_state(self) -> PlaybackState:
        """返回当前播放状态。"""

    @abstractmethod
    def get_position_ms(self) -> int:
        """返回当前播放位置（毫秒）。"""
