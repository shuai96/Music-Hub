"""播客领域模型（RSS 适配器推迟实现，此处仅定义模型）。"""

from dataclasses import dataclass


@dataclass
class Podcast:
    """播客实体。"""

    id: str
    title: str
    rss_url: str
    description: str = ""
    cover_url: str | None = None
