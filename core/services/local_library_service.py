"""本地音频库服务：导入/扫描本地文件、解析标签、检索与可选持久化。

只处理用户明确导入的本地音频文件；不绕过任何 DRM，不访问网络。受保护或
损坏的文件只记录日志并退化为文件名信息，绝尝试剥离保护。
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from core.domain.models.audio_file import AudioFile

if TYPE_CHECKING:  # 避免 core 在运行时依赖 infrastructure
    from infrastructure.database.repositories import LocalTrackRepository

logger = logging.getLogger(__name__)

try:
    from mutagen import File as _MutagenFile
except ImportError:  # mutagen 未安装时退化为文件名解析（标签解析为可选项）
    _MutagenFile = None


@dataclass
class LocalTrack:
    """本地音频条目；``path``（绝对路径）即稳定 ID。"""

    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    duration_ms: int = 0
    cover_path: str | None = None
    size: int = 0
    added_at: str | None = None

    @property
    def id(self) -> str:
        """稳定标识：文件绝对路径。"""
        return self.path


def _default_covers_dir() -> Path:
    """缓存封面目录：优先用配置，否则用 XDG 默认路径。"""
    try:
        from app.config import get_config

        covers = get_config().covers_dir
        if covers:
            return Path(covers)
    except Exception:  # 配置不可用时使用默认路径
        pass
    return Path.home() / ".local" / "share" / "musichub" / "covers"


def _tag_value(tags: object, key: str, attr: str | None = None) -> str:
    """从 mutagen 标签中取第一个有效文本值，兼容 ID3/VComment/MP4。"""
    if tags is None:
        return ""
    if attr and hasattr(tags, attr):
        value = getattr(tags, attr)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        if isinstance(value, str) and value.strip():
            return value.strip()
    getall = getattr(tags, "getall", None)
    if callable(getall):
        try:
            frames = getall(key)
            if frames:
                text = getattr(frames[0], "text", frames[0])
                if isinstance(text, (list, tuple)):
                    text = text[0] if text else ""
                if isinstance(text, str) and text.strip():
                    return text.strip()
        except Exception:
            pass
    try:
        value = tags.get(key)  # type: ignore[attr-defined]
    except Exception:
        value = None
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def _cover_bytes(audio: object, tags: object) -> tuple[bytes | None, str | None]:
    """提取内嵌封面二进制数据及其 MIME 类型。"""
    if tags is not None:
        getall = getattr(tags, "getall", None)
        if callable(getall):
            for frame in getall("APIC"):  # ID3 (MP3)
                data = getattr(frame, "data", None)
                if data:
                    mime = getattr(frame, "mime", None) or "image/jpeg"
                    return bytes(data), mime
    pictures = getattr(audio, "pictures", None)  # FLAC / Ogg Vorbis
    if pictures:
        picture = pictures[0]
        data = getattr(picture, "data", None)
        if data:
            mime = getattr(picture, "mime", None) or "image/jpeg"
            return bytes(data), mime
    if tags is not None:  # MP4/M4A
        try:
            covr = tags.get("covr")  # type: ignore[attr-defined]
        except Exception:
            covr = None
        if covr:
            cover = covr[0]
            fmt = getattr(cover, "imageformat", 1)
            mime = "image/png" if fmt == 0 else "image/jpeg"
            return bytes(cover), mime
    return None, None


def _write_cover(covers_dir: Path, track_id: str, data: bytes, mime: str) -> str:
    """把封面写入封面目录，返回落盘后的绝对路径。"""
    covers_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".png" if "png" in mime.lower() else ".jpg"
    name = hashlib.sha1(track_id.encode("utf-8")).hexdigest() + suffix
    target = covers_dir / name
    target.write_bytes(data)
    return str(target.resolve())


def parse_local_tags(
    path: str | Path, covers_dir: Path | str | None = None
) -> LocalTrack | None:
    """解析单个本地音频文件标签，返回 :class:`LocalTrack`。

    - 文件不存在或非音频文件：记录日志并返回 ``None``；
    - mutagen 缺失、文件无标签或损坏/受 DRM 保护：退化为基于文件名的基础
      信息（仅记录日志，不尝试剥离保护），仍返回一个 ``LocalTrack``；
    - 解析成功：填充标题/艺术家/专辑/时长/封面。
    """
    raw = Path(path).expanduser()
    try:
        resolved = raw.resolve(strict=True)
    except (OSError, RuntimeError):
        logger.warning("本地音频文件不存在，跳过: %s", path)
        return None
    if not resolved.is_file():
        logger.warning("本地路径不是文件，跳过: %s", path)
        return None

    base = {
        "path": str(resolved),
        "title": resolved.stem,
        "artist": "",
        "album": "",
        "duration_ms": 0,
        "cover_path": None,
        "size": resolved.stat().st_size,
        "added_at": datetime.now(timezone.utc).isoformat(),
    }

    if _MutagenFile is None:
        return LocalTrack(**base)

    try:
        audio = _MutagenFile(resolved)
    except Exception as exc:  # 损坏或受保护文件：只报告，不绕过保护
        logger.warning(
            "无法解析本地音频（可能损坏或受 DRM 保护），退化为文件名信息: %s (%s)",
            resolved,
            exc,
        )
        return LocalTrack(**base)

    if audio is None:
        return LocalTrack(**base)

    tags = getattr(audio, "tags", None)
    base["title"] = _tag_value(tags, "TIT2", attr="title") or resolved.stem
    base["artist"] = _tag_value(tags, "TPE1", attr="artist")
    base["album"] = _tag_value(tags, "TALB", attr="album")

    info = getattr(audio, "info", None)
    length = getattr(info, "length", 0) if info is not None else 0
    try:
        base["duration_ms"] = int(float(length) * 1000) if length else 0
    except (TypeError, ValueError):
        base["duration_ms"] = 0

    data, mime = _cover_bytes(audio, tags)
    if data and mime:
        try:
            directory = Path(covers_dir) if covers_dir is not None else _default_covers_dir()
            base["cover_path"] = _write_cover(
                directory, base["path"], data, mime
            )
        except Exception as exc:
            logger.warning("写入本地封面失败: %s (%s)", resolved, exc)

    return LocalTrack(**base)


class LocalLibraryService:
    """本地音频文件管理服务（标签解析 + 可选持久化）。"""

    SUPPORTED_FORMATS = {
        ".mp3",
        ".flac",
        ".wav",
        ".m4a",
        ".m4b",
        ".aac",
        ".ogg",
        ".opus",
        ".wma",
        ".ape",
        ".alac",
    }

    def __init__(
        self,
        repository: LocalTrackRepository | None = None,
        covers_dir: Path | str | None = None,
    ) -> None:
        """构造服务。

        :param repository: 可选的持久化仓储；未注入时保持纯内存行为。
        :param covers_dir: 可选的封面落盘目录；未给出时使用全局配置。
        """
        # 使用字典去重，文件绝对路径作为唯一标识
        self._audio_files: dict[str, LocalTrack] = {}
        self._repository = repository
        self._covers_dir = Path(covers_dir) if covers_dir is not None else None
        if repository is not None:
            for track in repository.list():
                self._audio_files[track.path] = track

    def add_files(self, file_paths: list[str]) -> int:
        """导入指定音频文件，返回新增数量"""
        added_count = 0

        for item in file_paths:
            path = Path(item).expanduser()

            if not path.is_file():
                continue

            if path.suffix.lower() not in self.SUPPORTED_FORMATS:
                continue

            track = parse_local_tags(path, self._covers_dir)
            if track is None:
                continue

            if track.path not in self._audio_files:
                self._audio_files[track.path] = track
                if self._repository is not None:
                    self._repository.add(track)
                added_count += 1

        return added_count

    def scan_directory(self, directory: str) -> int:
        """递归扫描文件夹"""
        root = Path(directory).expanduser()

        if not root.is_dir():
            return 0

        files = (
            str(path)
            for path in root.rglob("*")
            if path.is_file()
            and path.suffix.lower() in self.SUPPORTED_FORMATS
        )

        return self.add_files(list(files))

    def get_all(self) -> list[AudioFile]:
        """获取全部已导入音频（保持原 AudioFile 返回类型）"""
        return [
            AudioFile(
                path=track.path,
                title=track.title or Path(track.path).stem,
                extension=Path(track.path).suffix.lower().lstrip("."),
                size=track.size,
            )
            for track in self._audio_files.values()
        ]

    def get_tracks(self) -> list[LocalTrack]:
        """获取带完整标签信息的本地曲目列表。"""
        return list(self._audio_files.values())

    def count(self) -> int:
        """获取音频数量"""
        return len(self._audio_files)

    def clear(self):
        """清空音频列表（含持久化存储）"""
        self._audio_files.clear()
        if self._repository is not None:
            self._repository.clear()

    def search(self, keyword: str, limit: int | None = None) -> list[LocalTrack]:
        """按标题/艺术家/专辑做不区分大小写的子串检索。"""
        needle = str(keyword).strip().casefold()
        results = [
            track
            for track in self._audio_files.values()
            if needle in track.title.casefold()
            or needle in track.artist.casefold()
            or needle in track.album.casefold()
        ]
        if limit is not None:
            results = results[: max(0, limit)]
        return results

    def get_by_id(self, item_id: str) -> LocalTrack | None:
        """按稳定 ID（绝对路径）获取曲目。"""
        track = self._audio_files.get(item_id)
        if track is not None:
            return track
        if self._repository is not None:
            track = self._repository.get(item_id)
            if track is not None:
                self._audio_files[track.path] = track
        return track

    def remove(self, file_path: str) -> bool:
        """移除单个曲目（含持久化存储），返回是否确实移除。"""
        removed_memory = self._audio_files.pop(file_path, None) is not None
        removed_repo = False
        if self._repository is not None:
            removed_repo = self._repository.delete(file_path)
        return removed_memory or removed_repo
