"""SQLite 持久化层与业务服务单元测试（全程使用内存 SQLite，不触网、不改配置）。"""

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import StaticPool

from core.domain.enums import ContentType, SourceType
from core.domain.models.episode import Episode
from core.domain.models.favorite import Favorite
from core.domain.models.playback_record import PlaybackRecord
from core.domain.models.podcast import Podcast
from core.services.favorite_service import FavoriteService
from core.services.history_service import HistoryService
from core.services.subscription_service import SubscriptionService
from infrastructure.database import (
    Database,
    EpisodeRepository,
    FavoriteRepository,
    PlaybackRecordRepository,
    SettingRepository,
    SubscriptionRepository,
)


@pytest.fixture
def db():
    """每例一个全新的内存数据库。"""
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    database = Database(engine=engine)
    database.init_db()
    yield database
    engine.dispose()


def test_init_db_creates_all_tables(db):
    names = set(inspect(db.engine).get_table_names())
    assert {
        "subscriptions",
        "episode_cache",
        "favorites",
        "playback_records",
        "settings",
    } <= names


def test_database_accepts_explicit_path(tmp_path):
    """注入路径即可建库，无需读取全局配置。"""
    path = tmp_path / "nested" / "musichub.db"
    database = Database(path=path)
    database.init_db()
    assert path.exists()


# ---------------------- 仓储 CRUD ----------------------

def test_subscription_repository_crud(db):
    repo = SubscriptionRepository(db.session_factory)
    assert repo.list() == []

    podcast = Podcast(
        id="p1",
        title="播客一",
        rss_url="https://example.com/feed.xml",
        description="简介",
        cover_url="https://example.com/cover.jpg",
    )
    repo.add(podcast)
    assert repo.get("p1") == podcast
    assert repo.get("missing") is None

    # 同主键再 add 应更新而非重复插入
    repo.add(Podcast(id="p1", title="更新标题", rss_url="https://example.com/new.xml"))
    updated = repo.get("p1")
    assert updated.title == "更新标题"
    assert updated.rss_url == "https://example.com/new.xml"

    repo.add(Podcast(id="p2", title="播客二", rss_url="https://example.com/2.xml"))
    assert {p.id for p in repo.list()} == {"p1", "p2"}

    assert repo.delete("p1") is True
    assert repo.delete("p1") is False
    assert repo.get("p1") is None

    repo.clear()
    assert repo.list() == []


def test_episode_repository_crud(db):
    repo = EpisodeRepository(db.session_factory)
    episode = Episode(
        id="e1",
        podcast_id="p1",
        title="第一集",
        audio_url="https://example.com/e1.mp3",
        published_at="2026-01-01T00:00:00",
        duration_ms=3600000,
        description="描述",
    )
    repo.add(episode)
    assert repo.get("e1") == episode
    assert repo.list() == [episode]

    repo.add(Episode(id="e1", podcast_id="p1", title="改名", duration_ms=100))
    assert repo.get("e1").title == "改名"
    assert repo.get("e1").duration_ms == 100

    assert repo.delete("e1") is True
    assert repo.list() == []


def test_favorite_repository_crud(db):
    repo = FavoriteRepository(db.session_factory)
    favorite = Favorite(
        item_id="m1",
        content_type=ContentType.MUSIC,
        source=SourceType.LOCAL,
        created_at="2026-01-01T00:00:00",
    )
    repo.add(favorite)
    assert repo.get("m1") == favorite
    assert repo.list() == [favorite]

    repo.add(Favorite(item_id="m1", content_type=ContentType.PODCAST, source=SourceType.PODCAST_RSS))
    updated = repo.get("m1")
    assert updated.content_type == ContentType.PODCAST
    assert updated.source == SourceType.PODCAST_RSS

    assert repo.delete("m1") is True
    assert repo.delete("m1") is False
    repo.clear()
    assert repo.list() == []


def test_playback_record_repository_crud_and_ordering(db):
    repo = PlaybackRecordRepository(db.session_factory)
    repo.add(
        PlaybackRecord(
            item_id="a", source=SourceType.LOCAL, position_ms=1000,
            played_at="2026-01-01T00:00:00",
        )
    )
    repo.add(
        PlaybackRecord(
            item_id="b", source=SourceType.LOCAL, position_ms=2000,
            played_at="2026-01-02T00:00:00",
        )
    )
    # 列表按播放时间倒序
    assert [r.item_id for r in repo.list()] == ["b", "a"]

    # 同条目再次记录应更新进度
    repo.add(
        PlaybackRecord(
            item_id="a", source=SourceType.LOCAL, position_ms=8888,
            played_at="2026-01-03T00:00:00",
        )
    )
    assert repo.get("a").position_ms == 8888
    assert [r.item_id for r in repo.list()] == ["a", "b"]

    assert repo.delete("a") is True
    assert repo.get("a") is None
    repo.clear()
    assert repo.list() == []


def test_setting_repository_crud(db):
    repo = SettingRepository(db.session_factory)
    repo.add(("theme", "dark"))
    assert repo.get("theme") == ("theme", "dark")
    assert repo.get_value("theme") == "dark"

    repo.set_value("theme", "light")
    assert repo.get_value("theme") == "light"
    repo.set_value("volume", "0.5")
    assert {key for key, _ in repo.list()} == {"theme", "volume"}

    assert repo.delete("volume") is True
    assert repo.get_value("volume") is None
    repo.clear()
    assert repo.list() == []


# ---------------------- 服务委托 ----------------------

def test_subscription_service_delegates(db):
    service = SubscriptionService(SubscriptionRepository(db.session_factory))
    podcast = Podcast(id="p1", title="t", rss_url="u")
    service.add(podcast)
    assert service.contains("p1")
    assert service.list() == [podcast]
    assert service.remove("p1") is True
    assert not service.contains("p1")


def test_favorite_service_delegates(db):
    service = FavoriteService(FavoriteRepository(db.session_factory))
    favorite = Favorite(item_id="x", content_type=ContentType.MUSIC, source=SourceType.LOCAL)
    service.add(favorite)
    assert service.is_favorite("x")
    assert service.list() == [favorite]
    assert service.remove("x") is True
    assert not service.is_favorite("x")


def test_history_service_delegates(db):
    service = HistoryService(PlaybackRecordRepository(db.session_factory))
    service.record(
        PlaybackRecord(item_id="a", position_ms=100, played_at="2026-01-01T00:00:00")
    )
    service.record(
        PlaybackRecord(item_id="b", position_ms=200, played_at="2026-01-02T00:00:00")
    )
    assert [r.item_id for r in service.get_recent()] == ["b", "a"]
    assert [r.item_id for r in service.get_recent(limit=1)] == ["b"]
    assert service.get_progress("a").position_ms == 100
    assert service.get_progress("missing") is None

    service.clear()
    assert service.get_recent() == []


class _MemoryRepository:
    """纯 Python 仓储替身，用于证明服务层不依赖任何数据库框架。"""

    def __init__(self):
        self._data = {}

    def add(self, entity):
        self._data[entity.item_id] = entity

    def get(self, id):
        return self._data.get(id)

    def list(self):
        return list(self._data.values())

    def delete(self, id):
        return self._data.pop(id, None) is not None

    def clear(self):
        self._data.clear()


def test_favorite_service_accepts_plain_repository():
    service = FavoriteService(_MemoryRepository())
    favorite = Favorite(item_id="z", content_type=ContentType.MUSIC)
    service.add(favorite)
    assert service.is_favorite("z")
    assert service.list() == [favorite]
    assert service.remove("z") is True


# ---------------------- 备份与恢复 ----------------------

def test_backup_writes_file_and_restore_reads_it(db, tmp_path):
    repo = FavoriteRepository(db.session_factory)
    repo.add(
        Favorite(
            item_id="kept",
            content_type=ContentType.MUSIC,
            source=SourceType.LOCAL,
            created_at="2026-01-01T00:00:00",
        )
    )

    backup_file = tmp_path / "backup" / "musichub.db"
    db.backup(backup_file)
    assert backup_file.exists()
    assert backup_file.stat().st_size > 0

    repo.clear()
    assert repo.list() == []

    db.restore(backup_file)
    assert [f.item_id for f in repo.list()] == ["kept"]


def test_restore_missing_file_raises_storage_error(db, tmp_path):
    from core.errors import StorageError

    with pytest.raises(StorageError):
        db.restore(tmp_path / "none.db")
