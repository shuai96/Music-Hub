"""SQLite 持久化表定义（SQLAlchemy 2.x 声明式风格）。

这里定义的是"持久行"，与 ``core.domain.models`` 中的领域数据类相互独立：
领域对象不依赖 ORM，本模块负责把数据落库。时间字段统一用 ISO 字符串存储，
以便与领域模型中 ``str | None`` 的约定保持一致。
"""

from sqlalchemy import Boolean, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from core.domain.enums import ContentType, SourceType


class Base(DeclarativeBase):
    """所有数据库表的声明式基类。"""


class SubscriptionRow(Base):
    """播客订阅表。"""

    __tablename__ = "subscriptions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False, default="")
    rss_url: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cover_url: Mapped[str | None] = mapped_column(String, nullable=True)


class EpisodeCacheRow(Base):
    """播客分集缓存表（含播放进度标记）。"""

    __tablename__ = "episode_cache"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    podcast_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String, nullable=False, default="")
    audio_url: Mapped[str | None] = mapped_column(String, nullable=True)
    published_at: Mapped[str | None] = mapped_column(String, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    played: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class FavoriteRow(Base):
    """收藏表，以 item_id 为主键。"""

    __tablename__ = "favorites"

    item_id: Mapped[str] = mapped_column(String, primary_key=True)
    content_type: Mapped[str] = mapped_column(
        String, nullable=False, default=ContentType.MUSIC.value
    )
    source: Mapped[str] = mapped_column(
        String, nullable=False, default=SourceType.UNKNOWN.value
    )
    title: Mapped[str] = mapped_column(String, nullable=False, default="")
    created_at: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (Index("ix_favorites_created_at", "created_at"),)


class PlaybackRecordRow(Base):
    """播放记录表，以 item_id 为主键（每个条目只保留最新进度）。"""

    __tablename__ = "playback_records"

    item_id: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[str] = mapped_column(
        String, nullable=False, default=SourceType.UNKNOWN.value
    )
    position_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    played_at: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (Index("ix_playback_records_played_at", "played_at"),)


class SettingRow(Base):
    """通用键值设置表。"""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)


class LocalTrackRow(Base):
    """本地音频文件表（id 为绝对路径，path 唯一）。

    与领域层 ``LocalTrack`` 对应；仅存储标签与文件元数据，不涉及任何 DRM
    处理：受保护或损坏的文件在导入阶段即被跳过/降级，不会写入此表。
    """

    __tablename__ = "local_tracks"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    path: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String, nullable=False, default="")
    artist: Mapped[str] = mapped_column(String, nullable=False, default="")
    album: Mapped[str] = mapped_column(String, nullable=False, default="")
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cover_path: Mapped[str | None] = mapped_column(String, nullable=True)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    added_at: Mapped[str | None] = mapped_column(String, nullable=True)
