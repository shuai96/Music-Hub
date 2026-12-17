"""艺术家领域模型。"""

from dataclasses import dataclass


@dataclass
class Artist:
    """艺术家实体。"""

    id: str
    name: str
    cover_url: str | None = None
    description: str = ""
