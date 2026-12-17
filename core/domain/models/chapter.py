"""有声书章节领域模型。"""

from dataclasses import dataclass


@dataclass
class Chapter:
    """有声书章节实体。

    ``order`` 用于章节排序（越小越靠前）。
    """

    id: str
    book_id: str
    title: str
    audio_url: str | None = None
    duration_ms: int = 0
    order: int = 0
