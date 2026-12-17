"""播放历史业务服务（框架无关，仅依赖仓储接口）。"""

from core.domain.models.playback_record import PlaybackRecord
from core.interfaces.repository import Repository


class HistoryService:
    """播放记录与进度服务。"""

    def __init__(self, repository: Repository[PlaybackRecord, str]) -> None:
        self._repo = repository

    def record(self, record: PlaybackRecord) -> None:
        """记录/更新某条目的播放进度（仓储以 item_id 为准做 upsert）。"""
        self._repo.add(record)

    def get_recent(self, limit: int = 20) -> list[PlaybackRecord]:
        """按播放时间倒序返回最近 limit 条记录。"""
        return self._repo.list()[:limit]

    def get_progress(self, item_id: str) -> PlaybackRecord | None:
        """读取指定条目的最新播放进度，无记录时返回 None。"""
        return self._repo.get(item_id)

    def clear(self) -> None:
        """清空全部播放历史。"""
        self._repo.clear()
