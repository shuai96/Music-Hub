"""提供方扩展点。

接入新平台时只需继承 :class:`BaseProvider`：声明 ``provider_id``、
``display_name`` 与 ``get_capabilities``，并实现 ``search`` / ``get_detail``，
即可注册进 :class:`~core.services.search_service.ProviderRegistry`，
无需修改客户端或 UI 代码。

注意：仅实现官方/公开/合法来源；不接入 DRM 绕过、会员专属播放接口。
"""

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_item import AudioItem
from core.interfaces.provider import Provider

__all__ = ["BaseProvider", "Provider", "Capability"]


class BaseProvider(Provider):
    """提供方基类：提供通用默认实现与标准化条目构造器。

    ``provider_id`` / ``display_name`` / ``get_capabilities`` /
    ``search`` / ``get_detail`` 仍为抽象方法，由子类实现。
    """

    def is_available(self) -> bool:
        """默认可用，子类可按需覆盖（如检查凭据/网络）。"""
        return True

    def supports(self, cap: Capability) -> bool:
        """是否支持指定能力。"""
        return cap in self.get_capabilities()

    @staticmethod
    def _make_item(
        item_id: str,
        title: str,
        *,
        source: SourceType | None = None,
        content_type: ContentType = ContentType.MUSIC,
        artist: str = "",
        album: str = "",
        cover_url: str | None = None,
        duration_ms: int = 0,
        playable_url: str | None = None,
        official_url: str | None = None,
        capabilities: set[Capability] | None = None,
        extra: dict | None = None,
    ) -> AudioItem:
        """构造标准化 AudioItem，减少各适配器重复代码。"""
        return AudioItem(
            id=item_id,
            title=title,
            source=source or SourceType.UNKNOWN,
            content_type=content_type,
            artist=artist,
            album=album,
            cover_url=cover_url,
            duration_ms=duration_ms,
            playable_url=playable_url,
            official_url=official_url,
            capabilities=capabilities if capabilities is not None else set(),
            extra=extra if extra is not None else {},
        )
