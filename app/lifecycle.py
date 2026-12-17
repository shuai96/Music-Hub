"""应用生命周期：统一 startup / shutdown 钩子，并装配全部后端服务。

``ApplicationLifecycle.startup()`` 构建并返回一个 :class:`AppContext`，
其中持有数据库、统一搜索服务、播放器以及各业务服务；UI 只需消费该上下文，
不再自行创建服务实例。测试可注入内存 SQLite 的 ``Database``，从而完全离线
完成装配。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.config import AppConfig, get_config
from app.logging_config import setup_logging
from core.domain.enums import SourceType
from core.services.favorite_service import FavoriteService
from core.services.history_service import HistoryService
from core.services.local_library_service import LocalLibraryService
from core.services.search_service import SearchService
from core.services.subscription_service import SubscriptionService
from infrastructure.database import Database
from infrastructure.database.repositories import (
    FavoriteRepository,
    LocalTrackRepository,
    PlaybackRecordRepository,
    SubscriptionRepository,
)
from player import PlayerManager
from providers.internet_archive import InternetArchiveProvider
from providers.jamendo import JamendoProvider
from providers.librivox import LibriVoxProvider
from providers.local.adapter import LocalProvider
from providers.netease.adapter import NeteaseProvider
from providers.qqmusic.adapter import QQMusicProvider
from providers.wikimedia import WikimediaProvider


@dataclass
class AppContext:
    """应用级共享上下文：聚合数据库、搜索、播放器与业务服务。"""

    config: AppConfig
    database: Database
    search_service: SearchService
    player: PlayerManager
    favorite_service: FavoriteService
    history_service: HistoryService
    subscription_service: SubscriptionService
    local_library_service: LocalLibraryService
    local_provider: LocalProvider | None = None

    @property
    def providers(self) -> dict[SourceType, object]:
        """按来源索引已注册的提供方，供 UI 触发官方跳转等操作。"""
        return {
            provider.provider_id: provider
            for provider in self.search_service.registry.all()
        }


class ApplicationLifecycle:
    """管理应用级资源的初始化与释放。"""

    def __init__(
        self,
        config: AppConfig | None = None,
        database: Database | None = None,
    ) -> None:
        """构造生命周期。

        :param config: 应用配置，缺省取全局单例。
        :param database: 可选数据库实例（测试用内存库），缺省按配置路径创建。
        """
        self.config = config or get_config()
        self.logger: logging.Logger | None = None
        self._started = False
        self._database = database
        self.context: AppContext | None = None

    def startup(self) -> AppContext:
        """初始化目录、日志、数据库与全部服务，返回共享上下文。"""
        if self._started and self.context is not None:
            return self.context

        self.config.ensure_directories()
        self.logger = setup_logging(self.config)
        self.logger.info("MusicHub 启动，数据目录: %s", self.config.data_dir)

        database = self._database or Database(self.config.database_path)
        database.init_db()

        session_factory = database.session_factory
        local_tracks = LocalTrackRepository(session_factory)
        favorites = FavoriteRepository(session_factory)
        playback_records = PlaybackRecordRepository(session_factory)
        subscriptions = SubscriptionRepository(session_factory)

        # 本地音乐库与 LocalProvider 必须共享同一实例，导入的文件才能被搜索到。
        local_library = LocalLibraryService(local_tracks)
        local_provider = LocalProvider(local_library)

        search_service = SearchService()
        search_service.register(local_provider)
        search_service.register(NeteaseProvider())
        search_service.register(QQMusicProvider())
        # 即便未配置 client id 也照常注册：JamendoProvider.is_available() 会
        # 在无 key 时返回 False，SearchAggregator 自动将其跳过，行为保持一致。
        search_service.register(JamendoProvider(self.config.jamendo_client_id))
        search_service.register(LibriVoxProvider())
        search_service.register(InternetArchiveProvider())
        search_service.register(WikimediaProvider())

        context = AppContext(
            config=self.config,
            database=database,
            search_service=search_service,
            player=PlayerManager(),
            favorite_service=FavoriteService(favorites),
            history_service=HistoryService(playback_records),
            subscription_service=SubscriptionService(subscriptions),
            local_library_service=local_library,
            local_provider=local_provider,
        )

        self.context = context
        self._started = True
        self.logger.info("后端服务装配完成")
        return context

    def shutdown(self) -> None:
        """释放资源：关闭播放器与网络客户端，记录退出日志。"""
        if self.context is not None:
            stop = getattr(self.context.player, "stop", None)
            if callable(stop):
                stop()
            # 逐个关闭暴露 close() 的提供方（QQ音乐 / Jamendo / LibriVox 等），
            # 单个关闭失败不影响其余提供方与整个退出流程。
            for provider in self.context.search_service.registry.all():
                close = getattr(provider, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception as exc:  # 关闭失败不影响退出流程
                        if self.logger is not None:
                            self.logger.warning(
                                "关闭提供方 %s 失败: %s",
                                getattr(provider, "display_name", provider),
                                exc,
                            )

        if self.logger is not None:
            self.logger.info("MusicHub 退出")
        self._started = False
