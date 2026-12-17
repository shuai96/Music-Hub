"""收藏领域模型。"""

from dataclasses import dataclass

from core.domain.enums import ContentType, SourceType


@dataclass
class Favorite:
    """收藏实体。"""

    item_id: str
    content_type: ContentType = ContentType.MUSIC
    source: SourceType = SourceType.UNKNOWN
    created_at: str | None = None
