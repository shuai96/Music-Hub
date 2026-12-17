"""播客分集领域模型。"""

from dataclasses import dataclass


@dataclass
class Episode:
    """播客分集实体。"""

    id: str
    podcast_id: str
    title: str
    audio_url: str | None = None
    published_at: str | None = None
    duration_ms: int = 0
    description: str = ""
