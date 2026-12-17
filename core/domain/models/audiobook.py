"""有声书领域模型。"""

from dataclasses import dataclass


@dataclass
class Audiobook:
    """有声书实体。"""

    id: str
    title: str
    author: str = ""
    narrator: str = ""
    cover_url: str | None = None
    description: str = ""
