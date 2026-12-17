"""SQLAlchemy 仓储实现：负责持久行与领域数据对象的转换及 CRUD。

每个仓储都只依赖会话工厂，并实现 ``core.interfaces.repository.Repository``
契约；主键冲突时采用"存在则更新"的 upsert 语义。
"""

from contextlib import contextmanager
from enum import Enum
from typing import Callable, Generic, Iterator

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from core.domain.enums import ContentType, SourceType
from core.services.local_library_service import LocalTrack
from core.domain.models.episode import Episode
from core.domain.models.favorite import Favorite
from core.domain.models.playback_record import PlaybackRecord
from core.domain.models.podcast import Podcast
from core.errors import StorageError
from core.interfaces.repository import ID, T, Repository
from infrastructure.database.models import (
    EpisodeCacheRow,
    FavoriteRow,
    LocalTrackRow,
    PlaybackRecordRow,
    SettingRow,
    SubscriptionRow,
)

SessionFactory = Callable[[], Session]


def _enum_value(value: Enum | str) -> str:
    """把枚举或普通字符串统一为可入库的字符串。"""
    return value.value if isinstance(value, Enum) else str(value)


class _SqlRepository(Repository[T, ID], Generic[T, ID]):
    """仓储公共基类：持有会话工厂并提供带回滚的事务作用域。"""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    @contextmanager
    def _scope(self) -> Iterator[Session]:
        """开启会话，正常退出提交，异常回滚并包装为 StorageError。"""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception as exc:
            session.rollback()
            raise StorageError("仓储操作失败", exc) from exc
        finally:
            session.close()


class SubscriptionRepository(_SqlRepository[Podcast, str]):
    """播客订阅仓储。"""

    def add(self, entity: Podcast) -> None:
        with self._scope() as session:
            row = session.get(SubscriptionRow, entity.id)
            if row is None:
                session.add(self._to_row(entity))
            else:
                row.title = entity.title
                row.rss_url = entity.rss_url
                row.description = entity.description
                row.cover_url = entity.cover_url

    def get(self, id: str) -> Podcast | None:
        with self._scope() as session:
            row = session.get(SubscriptionRow, id)
            return self._to_domain(row) if row is not None else None

    def list(self) -> list[Podcast]:
        with self._scope() as session:
            return [self._to_domain(row) for row in session.scalars(select(SubscriptionRow))]

    def delete(self, id: str) -> bool:
        with self._scope() as session:
            row = session.get(SubscriptionRow, id)
            if row is None:
                return False
            session.delete(row)
            return True

    def clear(self) -> None:
        with self._scope() as session:
            session.execute(delete(SubscriptionRow))

    @staticmethod
    def _to_row(podcast: Podcast) -> SubscriptionRow:
        return SubscriptionRow(
            id=podcast.id,
            title=podcast.title,
            rss_url=podcast.rss_url,
            description=podcast.description,
            cover_url=podcast.cover_url,
        )

    @staticmethod
    def _to_domain(row: SubscriptionRow) -> Podcast:
        return Podcast(
            id=row.id,
            title=row.title,
            rss_url=row.rss_url,
            description=row.description,
            cover_url=row.cover_url,
        )


class EpisodeRepository(_SqlRepository[Episode, str]):
    """播客分集缓存仓储。"""

    def add(self, entity: Episode) -> None:
        with self._scope() as session:
            row = session.get(EpisodeCacheRow, entity.id)
            if row is None:
                session.add(self._to_row(entity))
            else:
                row.podcast_id = entity.podcast_id
                row.title = entity.title
                row.audio_url = entity.audio_url
                row.published_at = entity.published_at
                row.duration_ms = entity.duration_ms
                row.description = entity.description

    def get(self, id: str) -> Episode | None:
        with self._scope() as session:
            row = session.get(EpisodeCacheRow, id)
            return self._to_domain(row) if row is not None else None

    def list(self) -> list[Episode]:
        with self._scope() as session:
            return [self._to_domain(row) for row in session.scalars(select(EpisodeCacheRow))]

    def delete(self, id: str) -> bool:
        with self._scope() as session:
            row = session.get(EpisodeCacheRow, id)
            if row is None:
                return False
            session.delete(row)
            return True

    def clear(self) -> None:
        with self._scope() as session:
            session.execute(delete(EpisodeCacheRow))

    @staticmethod
    def _to_row(episode: Episode) -> EpisodeCacheRow:
        return EpisodeCacheRow(
            id=episode.id,
            podcast_id=episode.podcast_id,
            title=episode.title,
            audio_url=episode.audio_url,
            published_at=episode.published_at,
            duration_ms=episode.duration_ms,
            description=episode.description,
        )

    @staticmethod
    def _to_domain(row: EpisodeCacheRow) -> Episode:
        return Episode(
            id=row.id,
            podcast_id=row.podcast_id,
            title=row.title,
            audio_url=row.audio_url,
            published_at=row.published_at,
            duration_ms=row.duration_ms,
            description=row.description,
        )


class FavoriteRepository(_SqlRepository[Favorite, str]):
    """收藏仓储，以 item_id 为主键。"""

    def add(self, entity: Favorite) -> None:
        with self._scope() as session:
            row = session.get(FavoriteRow, entity.item_id)
            if row is None:
                session.add(self._to_row(entity))
            else:
                row.content_type = _enum_value(entity.content_type)
                row.source = _enum_value(entity.source)
                row.title = getattr(entity, "title", "") or ""
                row.created_at = entity.created_at

    def get(self, id: str) -> Favorite | None:
        with self._scope() as session:
            row = session.get(FavoriteRow, id)
            return self._to_domain(row) if row is not None else None

    def list(self) -> list[Favorite]:
        with self._scope() as session:
            return [self._to_domain(row) for row in session.scalars(select(FavoriteRow))]

    def delete(self, id: str) -> bool:
        with self._scope() as session:
            row = session.get(FavoriteRow, id)
            if row is None:
                return False
            session.delete(row)
            return True

    def clear(self) -> None:
        with self._scope() as session:
            session.execute(delete(FavoriteRow))

    @staticmethod
    def _to_row(favorite: Favorite) -> FavoriteRow:
        return FavoriteRow(
            item_id=favorite.item_id,
            content_type=_enum_value(favorite.content_type),
            source=_enum_value(favorite.source),
            title=getattr(favorite, "title", "") or "",
            created_at=favorite.created_at,
        )

    @staticmethod
    def _to_domain(row: FavoriteRow) -> Favorite:
        return Favorite(
            item_id=row.item_id,
            content_type=ContentType(row.content_type),
            source=SourceType(row.source),
            created_at=row.created_at,
        )


class PlaybackRecordRepository(_SqlRepository[PlaybackRecord, str]):
    """播放记录仓储，以 item_id 为主键，列表按播放时间倒序。"""

    def add(self, entity: PlaybackRecord) -> None:
        with self._scope() as session:
            row = session.get(PlaybackRecordRow, entity.item_id)
            if row is None:
                session.add(self._to_row(entity))
            else:
                row.source = _enum_value(entity.source)
                row.position_ms = entity.position_ms
                row.played_at = entity.played_at

    def get(self, id: str) -> PlaybackRecord | None:
        with self._scope() as session:
            row = session.get(PlaybackRecordRow, id)
            return self._to_domain(row) if row is not None else None

    def list(self) -> list[PlaybackRecord]:
        with self._scope() as session:
            rows = session.scalars(
                select(PlaybackRecordRow).order_by(PlaybackRecordRow.played_at.desc())
            )
            return [self._to_domain(row) for row in rows]

    def delete(self, id: str) -> bool:
        with self._scope() as session:
            row = session.get(PlaybackRecordRow, id)
            if row is None:
                return False
            session.delete(row)
            return True

    def clear(self) -> None:
        with self._scope() as session:
            session.execute(delete(PlaybackRecordRow))

    @staticmethod
    def _to_row(record: PlaybackRecord) -> PlaybackRecordRow:
        return PlaybackRecordRow(
            item_id=record.item_id,
            source=_enum_value(record.source),
            position_ms=record.position_ms,
            played_at=record.played_at,
        )

    @staticmethod
    def _to_domain(row: PlaybackRecordRow) -> PlaybackRecord:
        return PlaybackRecord(
            item_id=row.item_id,
            source=SourceType(row.source),
            position_ms=row.position_ms,
            played_at=row.played_at,
        )


# 设置项以 (键, 值) 二元组作为实体，主键为键。
Setting = tuple[str, str | None]


class SettingRepository(_SqlRepository[Setting, str]):
    """键值设置仓储。"""

    def add(self, entity: Setting) -> None:
        key, value = entity
        with self._scope() as session:
            row = session.get(SettingRow, key)
            if row is None:
                session.add(SettingRow(key=key, value=value))
            else:
                row.value = value

    def get(self, id: str) -> Setting | None:
        with self._scope() as session:
            row = session.get(SettingRow, id)
            return (row.key, row.value) if row is not None else None

    def list(self) -> list[Setting]:
        with self._scope() as session:
            return [(row.key, row.value) for row in session.scalars(select(SettingRow))]

    def delete(self, id: str) -> bool:
        with self._scope() as session:
            row = session.get(SettingRow, id)
            if row is None:
                return False
            session.delete(row)
            return True

    def clear(self) -> None:
        with self._scope() as session:
            session.execute(delete(SettingRow))

    def get_value(self, key: str) -> str | None:
        """便捷读取：直接返回键对应的值。"""
        entry = self.get(key)
        return entry[1] if entry is not None else None

    def set_value(self, key: str, value: str | None) -> None:
        """便捷写入：设置键值。"""
        self.add((key, value))


class LocalTrackRepository(_SqlRepository[LocalTrack, str]):
    """本地音频文件仓储，以绝对路径（``LocalTrack.id``）为主键。"""

    def add(self, entity: LocalTrack) -> None:
        with self._scope() as session:
            row = session.get(LocalTrackRow, entity.id)
            if row is None:
                session.add(self._to_row(entity))
            else:
                self._update_row(row, entity)

    def get(self, id: str) -> LocalTrack | None:
        with self._scope() as session:
            row = session.get(LocalTrackRow, id)
            return self._to_domain(row) if row is not None else None

    def list(self) -> list[LocalTrack]:
        with self._scope() as session:
            return [self._to_domain(row) for row in session.scalars(select(LocalTrackRow))]

    def delete(self, id: str) -> bool:
        with self._scope() as session:
            row = session.get(LocalTrackRow, id)
            if row is None:
                return False
            session.delete(row)
            return True

    def clear(self) -> None:
        with self._scope() as session:
            session.execute(delete(LocalTrackRow))

    def search(self, keyword: str, limit: int | None = None) -> list[LocalTrack]:
        """按标题/艺术家/专辑做不区分大小写的子串检索。"""
        # 转义 LIKE 通配符，避免关键词中的 % / _ 被当作模式匹配。
        escaped = (
            str(keyword).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        with self._scope() as session:
            stmt = select(LocalTrackRow).where(
                or_(
                    LocalTrackRow.title.ilike(pattern, escape="\\"),
                    LocalTrackRow.artist.ilike(pattern, escape="\\"),
                    LocalTrackRow.album.ilike(pattern, escape="\\"),
                )
            )
            if limit is not None:
                stmt = stmt.limit(max(0, limit))
            return [self._to_domain(row) for row in session.scalars(stmt)]

    @staticmethod
    def _to_row(track: LocalTrack) -> LocalTrackRow:
        return LocalTrackRow(
            id=track.id,
            path=track.path,
            title=track.title,
            artist=track.artist,
            album=track.album,
            duration_ms=track.duration_ms,
            cover_path=track.cover_path,
            size=track.size,
            added_at=track.added_at,
        )

    @staticmethod
    def _update_row(row: LocalTrackRow, track: LocalTrack) -> None:
        row.path = track.path
        row.title = track.title
        row.artist = track.artist
        row.album = track.album
        row.duration_ms = track.duration_ms
        row.cover_path = track.cover_path
        row.size = track.size
        row.added_at = track.added_at

    @staticmethod
    def _to_domain(row: LocalTrackRow) -> LocalTrack:
        return LocalTrack(
            path=row.path,
            title=row.title,
            artist=row.artist,
            album=row.album,
            duration_ms=row.duration_ms,
            cover_path=row.cover_path,
            size=row.size,
            added_at=row.added_at,
        )
