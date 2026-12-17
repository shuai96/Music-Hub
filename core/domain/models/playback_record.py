"""播放记录领域模型。"""

from dataclasses import dataclass

from core.domain.enums import SourceType


@dataclass
class PlaybackRecord:
    """播放记录实体。"""

    item_id: str
    position_ms: int = 0
    played_at: str | None = None
    source: SourceType = SourceType.UNKNOWN
