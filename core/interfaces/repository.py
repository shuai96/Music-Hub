"""框架无关的通用仓储接口。

核心层通过该抽象契约访问持久化能力，从而不依赖 SQLAlchemy 等具体框架；
具体仓储（基础设施层）负责把持久行与领域数据对象相互转换。
"""

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

# T: 仓储管理的实体类型；ID: 主键类型。
T = TypeVar("T")
ID = TypeVar("ID")


class Repository(ABC, Generic[T, ID]):
    """通用仓储接口：定义最基本的 CRUD 契约。

    具体仓储在基础设施层实现本接口，并对新增重复主键等行为做"更新即插入"
    （upsert）处理。上层业务服务只依赖本接口，不感知底层存储技术。
    """

    @abstractmethod
    def add(self, entity: T) -> None:
        """新增或更新一个实体（以主键为准）。"""

    @abstractmethod
    def get(self, id: ID) -> T | None:
        """按主键获取实体，不存在时返回 None。"""

    @abstractmethod
    def list(self) -> list[T]:
        """返回全部实体。"""

    @abstractmethod
    def delete(self, id: ID) -> bool:
        """按主键删除实体，返回是否确实删除了一条记录。"""

    @abstractmethod
    def clear(self) -> None:
        """清空仓储中的全部实体。"""
