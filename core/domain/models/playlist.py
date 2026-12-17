"""歌单领域模型。"""

from dataclasses import dataclass, field


@dataclass
class Playlist:
    """歌单实体。"""

    id: str
    title: str
    description: str = ""
    cover_url: str | None = None
    item_ids: list[str] = field(default_factory=list)
