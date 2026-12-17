"""收藏业务服务（框架无关，仅依赖仓储接口）。"""

from core.domain.models.favorite import Favorite
from core.interfaces.repository import Repository


class FavoriteService:
    """收藏的增删改查，全部委托给注入的仓储。"""

    def __init__(self, repository: Repository[Favorite, str]) -> None:
        self._repository = repository

    def add(self, favorite: Favorite) -> None:
        """新增或更新一个收藏。"""
        self._repository.add(favorite)

    def remove(self, item_id: str) -> bool:
        """按条目 ID 移除收藏，返回是否确实删除了一条记录。"""
        return self._repository.delete(item_id)

    def list(self) -> list[Favorite]:
        """列出全部收藏。"""
        return self._repository.list()

    def is_favorite(self, item_id: str) -> bool:
        """判断指定条目是否已收藏。"""
        return self._repository.get(item_id) is not None
