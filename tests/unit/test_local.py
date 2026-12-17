"""阶段 8 本地音频系统单元测试：全程内存 SQLite + tmp_path，不联网。"""

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from core.domain.enums import Capability, ContentType, SourceType
from core.domain.models.audio_file import AudioFile
from core.services import local_library_service as lls
from core.services.local_library_service import (
    LocalLibraryService,
    LocalTrack,
    parse_local_tags,
)
from infrastructure.database import Database
from infrastructure.database.repositories import LocalTrackRepository
from providers.local import LocalProvider


# --------------------------------------------------------------------------
# fixtures / helpers
# --------------------------------------------------------------------------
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


class _FakeFrame:
    def __init__(self, data: bytes, mime: str):
        self.data = data
        self.mime = mime


class _FakeTags:
    def __init__(self, title: str, artist: str, album: str, cover: _FakeFrame | None = None):
        self.title = title
        self.artist = artist
        self.album = album
        self._cover = cover

    def getall(self, key):
        if key == "APIC" and self._cover is not None:
            return [self._cover]
        return []

    def get(self, key, default=None):
        return default


class _FakeInfo:
    def __init__(self, length: float):
        self.length = length


class _FakeAudio:
    def __init__(self, tags: _FakeTags, length: float):
        self.tags = tags
        self.info = _FakeInfo(length)
        self.pictures = []


def _patch_fake_mutagen(monkeypatch, *, length=1.5, cover=False):
    """让 mutagen.File 返回带完整标签/封面的假对象。"""

    def fake_file(path):
        frame = _FakeFrame(b"fake-jpeg-bytes", "image/jpeg") if cover else None
        return _FakeAudio(
            _FakeTags(f"标题-{Path(path).stem}", "TestArtist", "TestAlbum", frame),
            length,
        )

    monkeypatch.setattr(lls, "_MutagenFile", fake_file)


def _make_audio_files(tmp_path: Path, names=("a.mp3", "b.flac")) -> list[str]:
    paths = []
    for name in names:
        p = tmp_path / name
        p.write_bytes(b"dummy audio payload")
        paths.append(str(p))
    return paths


# --------------------------------------------------------------------------
# 标签解析
# --------------------------------------------------------------------------
def test_parse_tags_with_mutagen(monkeypatch, tmp_path):
    covers = tmp_path / "covers"
    _patch_fake_mutagen(monkeypatch, length=2.5, cover=True)

    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"x")
    track = parse_local_tags(audio, covers_dir=covers)

    assert track is not None
    assert track.title == "标题-song"
    assert track.artist == "TestArtist"
    assert track.album == "TestAlbum"
    assert track.duration_ms == 2500
    assert track.id == track.path == str(audio.resolve())
    assert track.cover_path and Path(track.cover_path).is_file()
    assert Path(track.cover_path).parent == covers


def test_parse_tags_fallback_without_mutagen(monkeypatch, tmp_path):
    monkeypatch.setattr(lls, "_MutagenFile", None)
    audio = tmp_path / "JustFileName.mp3"
    audio.write_bytes(b"x")

    track = parse_local_tags(audio)
    assert track is not None
    assert track.title == "JustFileName"
    assert track.artist == ""
    assert track.album == ""
    assert track.duration_ms == 0


def test_parse_tags_logs_and_falls_back_on_corrupt(monkeypatch, tmp_path, caplog):
    def broken_file(path):
        raise RuntimeError("corrupt / DRM protected")

    monkeypatch.setattr(lls, "_MutagenFile", broken_file)
    audio = tmp_path / "broken.mp3"
    audio.write_bytes(b"x")

    track = parse_local_tags(audio)
    assert track is not None
    assert track.title == "broken"  # 降级为文件名，不抛异常
    assert "DRM" in caplog.text or "无法解析" in caplog.text


def test_parse_tags_missing_file_returns_none(tmp_path):
    assert parse_local_tags(tmp_path / "nope.mp3") is None


# --------------------------------------------------------------------------
# LocalProvider
# --------------------------------------------------------------------------
def test_provider_capabilities_and_metadata():
    provider = LocalProvider()
    assert provider.provider_id == SourceType.LOCAL
    assert provider.display_name == "本地音乐"
    assert provider.get_capabilities() == {
        Capability.SEARCH,
        Capability.GET_DETAIL,
        Capability.PLAY,
    }
    assert provider.supports(Capability.PLAY)
    assert not provider.supports(Capability.DOWNLOAD)
    assert not provider.supports(Capability.OFFICIAL_LINK)
    assert provider.is_available() is True


def test_provider_search_and_detail_with_playable_url(monkeypatch, tmp_path):
    _patch_fake_mutagen(monkeypatch)
    library = LocalLibraryService(covers_dir=tmp_path / "covers")
    library.add_files(_make_audio_files(tmp_path))
    provider = LocalProvider(library)

    results = provider.search("testartist")  # 按 artist 匹配，大小写不敏感
    assert len(results) == 2
    item = results[0]
    assert item.source == SourceType.LOCAL
    assert item.content_type == ContentType.MUSIC
    assert item.artist == "TestArtist"
    assert item.album == "TestAlbum"
    assert item.duration_ms == 1500
    assert item.official_url is None
    assert item.playable_url and item.playable_url.startswith("file://")
    assert item.can_play() is True
    assert Capability.PLAY in item.capabilities

    # 按标题子串匹配
    assert len(provider.search("标题-a")) == 1
    # get_detail 以绝对路径（稳定 ID）查找
    detail = provider.get_detail(item.id)
    assert detail is not None and detail.id == item.id
    assert provider.get_detail("/missing/path.mp3") is None


def test_provider_parse_tags_delegates(monkeypatch, tmp_path):
    _patch_fake_mutagen(monkeypatch)
    audio = tmp_path / "x.mp3"
    audio.write_bytes(b"x")
    track = LocalProvider().parse_tags(audio)
    assert track is not None and track.title == "标题-x"


# --------------------------------------------------------------------------
# 服务层：向后兼容 + 新增能力
# --------------------------------------------------------------------------
def test_library_legacy_methods_backward_compatible(tmp_path):
    library = LocalLibraryService()
    files = _make_audio_files(tmp_path)

    assert library.add_files(files) == 2
    assert library.add_files(files) == 0  # 去重
    assert library.count() == 2

    all_files = library.get_all()
    assert all(isinstance(audio, AudioFile) for audio in all_files)
    assert {audio.title for audio in all_files} == {"a", "b"}
    assert all(audio.extension in {"mp3", "flac"} for audio in all_files)
    assert all(audio.path and audio.size >= 0 for audio in all_files)

    library.clear()
    assert library.count() == 0
    assert library.get_all() == []


def test_library_scan_directory_and_search(monkeypatch, tmp_path):
    _patch_fake_mutagen(monkeypatch)
    nested = tmp_path / "nested"
    nested.mkdir()
    _make_audio_files(nested, names=("one.mp3", "two.flac", "notes.txt"))

    library = LocalLibraryService()
    assert library.scan_directory(str(tmp_path)) == 2

    assert len(library.search("testartist")) == 2
    assert len(library.search("ALBUM")) == 2
    assert library.search("no-match") == []
    assert len(library.search("")) == 2

    tracks = library.get_tracks()
    assert all(isinstance(t, LocalTrack) for t in tracks)
    assert library.get_by_id(tracks[0].path) is tracks[0]
    assert library.get_by_id("missing") is None

    assert library.remove(tracks[0].path) is True
    assert library.remove(tracks[0].path) is False
    assert library.count() == 1


# --------------------------------------------------------------------------
# 仓储 CRUD + 持久化
# --------------------------------------------------------------------------
def test_local_track_repository_crud_and_search(db):
    repo = LocalTrackRepository(db.session_factory)
    assert repo.list() == []

    repo.add(LocalTrack(path="/music/a.mp3", title="Song A", artist="Artist", album="Rock"))
    repo.add(LocalTrack(path="/music/b.flac", title="Song B", artist="Other", album="Jazz"))
    assert {t.path for t in repo.list()} == {"/music/a.mp3", "/music/b.flac"}
    assert repo.get("/music/a.mp3").title == "Song A"
    assert repo.get("missing") is None

    # 同主键再 add 应更新
    repo.add(LocalTrack(path="/music/a.mp3", title="Renamed", artist="Artist", album="Rock"))
    assert repo.get("/music/a.mp3").title == "Renamed"

    assert [t.path for t in repo.search("rock")] == ["/music/a.mp3"]
    assert [t.path for t in repo.search("RENAMED")] == ["/music/a.mp3"]  # 大小写不敏感
    assert [t.path for t in repo.search("song")] == ["/music/b.flac"]
    assert repo.search("none") == []
    assert len(repo.search("song", limit=1)) == 1

    assert repo.delete("/music/a.mp3") is True
    assert repo.delete("/music/a.mp3") is False
    repo.clear()
    assert repo.list() == []


def test_library_persists_across_instances(tmp_path):
    """两个服务实例共享同一仓储：新增/删除/清空均持久化。"""
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    database = Database(engine=engine)
    database.init_db()
    repo = LocalTrackRepository(database.session_factory)

    try:
        service1 = LocalLibraryService(repository=repo, covers_dir=tmp_path / "covers")
        service1.add_files(_make_audio_files(tmp_path))

        # 新实例从仓储恢复
        service2 = LocalLibraryService(repository=repo)
        assert service2.count() == 2
        # 标签数据随仓储持久化（此例无 monkeypatch，回退标题为文件名）
        assert len(service2.search("a")) == 1
        assert len(service2.get_all()) == 2
        assert service2.get_by_id(service1.get_tracks()[0].path) is not None

        # 删除持久化：再建实例也看不到
        removed_path = service2.get_tracks()[0].path
        assert service2.remove(removed_path) is True
        service3 = LocalLibraryService(repository=repo)
        assert service3.count() == 1
        assert service3.get_by_id(removed_path) is None

        # 清空持久化
        service3.clear()
        service4 = LocalLibraryService(repository=repo)
        assert service4.count() == 0
        assert repo.list() == []
    finally:
        engine.dispose()
