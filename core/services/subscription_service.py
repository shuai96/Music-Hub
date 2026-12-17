"""播客订阅业务服务（框架无关，仅依赖仓储接口）。"""

from core.domain.models.podcast import Podcast
from core.interfaces.repository import Repository


class SubscriptionService:
    """播客订阅的增删改查，全部委托给注入的仓储。"""

    def __init__(self, repository: Repository[Podcast, str]) -> None:
        self._repository = repository

    def add(self, podcast: Podcast) -> None:
        """新增或更新一个订阅。"""
        self._repository.add(podcast)

    def remove(self, podcast_id: str) -> bool:
        """按 ID 移除订阅，返回是否确实删除了一条记录。"""
        return self._repository.delete(podcast_id)

    def list(self) -> list[Podcast]:
        """列出全部订阅。"""
        return self._repository.list()

    def contains(self, podcast_id: str) -> bool:
        """判断指定播客是否已订阅。"""
        return self._repository.get(podcast_id) is not None
