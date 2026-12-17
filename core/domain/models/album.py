"""专辑领域模型。"""

from dataclasses import dataclass


@dataclass
class Album:
    """专辑实体。"""

    id: str
    title: str
    artist: str = ""
    cover_url: str | None = None
    description: str = ""
