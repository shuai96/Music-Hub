"""本地歌词读取服务的单元测试。

全部使用 tmp_path 下的本地文件构造数据，不访问网络、不导入 Qt。
内嵌歌词用 mutagen 生成最小 MP3（ID3 标签 + 静音 MPEG 帧）。
"""

from pathlib import Path

from core.domain.enums import ContentType, SourceType
from core.interfaces.player import PlaybackResource
from core.services.lyrics_service import (
    LyricsService,
    LyricLine,
    load_lyrics_for_path,
    parse_lrc,
)
from ui.pages import to_playback_resource

from core.domain.enums import Capability
from core.domain.models.audio_item import AudioItem


# ----------------------------------------------------------------------
# parse_lrc
# ----------------------------------------------------------------------
def test_parse_lrc_multiple_timestamps():
    lines = parse_lrc("[00:12.00][00:24.00]重复的歌词")
    assert lines == [LyricLine(12000, "重复的歌词"), LyricLine(24000, "重复的歌词")]


def test_parse_lrc_skips_metadata_and_empty_text():
    text = (
        "[ar:歌手]\n[ti:标题]\n[al:专辑]\n[by:某人]\n[offset:500]\n"
        "[00:01.00]    \n[00:02.00]真正的歌词\n"
    )
    assert parse_lrc(text) == [LyricLine(2000, "真正的歌词")]


def test_parse_lrc_sorts_by_time_stably():
    text = "[00:20.00]C\n[00:05.00]A\n[00:12.00]B"
    assert parse_lrc(text) == [
        LyricLine(5000, "A"),
        LyricLine(12000, "B"),
        LyricLine(20000, "C"),
    ]


def test_parse_lrc_mm_ss_and_millis():
    lines = parse_lrc("[00:09]九秒\n[01:05.500]六十五秒半")
    assert lines == [LyricLine(9000, "九秒"), LyricLine(65500, "六十五秒半")]


def test_parse_lrc_tolerates_bom_and_crlf():
    text = "\ufeff[ti:X]\r\n[00:01.00]第一行\r\n[00:02.50]第二行\r\n"
    assert parse_lrc(text) == [
        LyricLine(1000, "第一行"),
        LyricLine(2500, "第二行"),
    ]


def test_parse_lrc_empty_or_malformed_returns_empty():
    assert parse_lrc("") == []
    assert parse_lrc("[ar:只有元数据]\n[ti:无歌词]") == []
    assert parse_lrc("[00:xx]无效时间\n这行没有时间戳\n[]") == []
    assert parse_lrc("[00:01.00]   ") == []


def test_parse_lrc_clamps_negative_like_values():
    # 所有时间来自数字，不应为负；超大分钟数也不会被钳成负数。
    assert all(line.time_ms >= 0 for line in parse_lrc("[999:59.999]尾行"))


# ----------------------------------------------------------------------
# load_lyrics_for_path
# ----------------------------------------------------------------------
def _write_min_mp3(path: Path, frames: int = 5) -> None:
    """写入可被 mutagen 识别的最小静音 MP3（仅含帧头，不解码）。"""
    frame = bytes([0xFF, 0xFB, 0x90, 0x00]) + b"\x00" * (417 - 4)
    path.write_bytes(frame * frames)


def _write_id3(path: Path, *frames) -> None:
    from mutagen.id3 import ID3

    tags = ID3()
    for frame in frames:
        tags.add(frame)
    tags.save(str(path))


def test_load_sidecar_lrc(tmp_path: Path):
    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"dummy audio bytes")
    (tmp_path / "song.lrc").write_text(
        "[00:01.00]旁文件歌词一\n[00:02.00]旁文件歌词二", encoding="utf-8"
    )
    assert load_lyrics_for_path(str(audio)) == [
        LyricLine(1000, "旁文件歌词一"),
        LyricLine(2000, "旁文件歌词二"),
    ]


def test_load_sidecar_uppercase_extension(tmp_path: Path):
    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"dummy")
    (tmp_path / "song.LRC").write_text("[00:03.00]大写扩展名", encoding="utf-8")
    assert load_lyrics_for_path(audio) == [LyricLine(3000, "大写扩展名")]


def test_load_sidecar_gb18030_fallback(tmp_path: Path):
    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"dummy")
    (tmp_path / "song.lrc").write_bytes(
        "[00:01.00]中文歌词".encode("gb18030")
    )
    assert load_lyrics_for_path(audio) == [LyricLine(1000, "中文歌词")]


def test_load_from_file_uri_with_encoded_space(tmp_path: Path):
    audio = tmp_path / "my song.mp3"
    audio.write_bytes(b"dummy")
    (tmp_path / "my song.lrc").write_text("[00:05.00]URI 歌词", encoding="utf-8")
    uri = audio.as_uri()  # file:///.../my%20song.mp3
    assert "%20" in uri
    assert load_lyrics_for_path(uri) == [LyricLine(5000, "URI 歌词")]


def test_load_embedded_uslt_lrc_formatted(tmp_path: Path):
    from mutagen.id3 import USLT

    audio = tmp_path / "uslt.mp3"
    _write_min_mp3(audio)
    _write_id3(
        audio,
        USLT(encoding=3, lang="eng", desc="", text="[00:01.00]内嵌一\n[00:02.50]内嵌二"),
    )
    assert load_lyrics_for_path(audio) == [
        LyricLine(1000, "内嵌一"),
        LyricLine(2500, "内嵌二"),
    ]


def test_load_embedded_uslt_plain_text(tmp_path: Path):
    from mutagen.id3 import USLT

    audio = tmp_path / "uslt_plain.mp3"
    _write_min_mp3(audio)
    _write_id3(audio, USLT(encoding=3, lang="eng", desc="", text="一整段纯文本歌词"))
    assert load_lyrics_for_path(audio) == [LyricLine(0, "一整段纯文本歌词")]


def test_load_embedded_sylt_preferred_over_uslt(tmp_path: Path):
    from mutagen.id3 import SYLT, USLT

    audio = tmp_path / "sylt.mp3"
    _write_min_mp3(audio)
    _write_id3(
        audio,
        USLT(encoding=3, lang="eng", desc="", text="[00:09.00]不应被选用"),
        SYLT(
            encoding=3,
            lang="eng",
            desc="",
            format=2,
            type=1,
            text=[("同步二", 2000), ("同步一", 1000)],
        ),
    )
    # SYLT 有精确时间，应优先于 USLT；并按时间排序。
    assert load_lyrics_for_path(audio) == [
        LyricLine(1000, "同步一"),
        LyricLine(2000, "同步二"),
    ]


def test_load_embedded_sylt_only(tmp_path: Path):
    from mutagen.id3 import SYLT

    audio = tmp_path / "sylt_only.mp3"
    _write_min_mp3(audio)
    _write_id3(
        audio,
        SYLT(
            encoding=3,
            lang="eng",
            desc="",
            format=2,
            type=1,
            text=[("甲", 0), ("乙", 1500)],
        ),
    )
    assert load_lyrics_for_path(audio) == [
        LyricLine(0, "甲"),
        LyricLine(1500, "乙"),
    ]


def test_load_no_lyrics_returns_empty(tmp_path: Path):
    audio = tmp_path / "silent.mp3"
    _write_min_mp3(audio)  # 无任何歌词帧，也没有旁文件
    assert load_lyrics_for_path(audio) == []


def test_load_missing_corrupt_and_network_return_empty(tmp_path: Path):
    assert load_lyrics_for_path(tmp_path / "missing.mp3") == []

    corrupt = tmp_path / "corrupt.mp3"
    corrupt.write_bytes(b"this is definitely not an audio file")
    assert load_lyrics_for_path(corrupt) == []

    assert load_lyrics_for_path("https://example.invalid/song.mp3") == []


def test_lyrics_service_load_uses_extra_path(tmp_path: Path):
    audio = tmp_path / "svc.mp3"
    audio.write_bytes(b"dummy")
    (tmp_path / "svc.lrc").write_text("[00:07.00]服务歌词", encoding="utf-8")
    resource = PlaybackResource(
        url=audio.as_uri(),
        title="svc",
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
        extra={"path": str(audio)},
    )
    assert LyricsService().load(resource) == [LyricLine(7000, "服务歌词")]


# ----------------------------------------------------------------------
# to_playback_resource 透传 artist / id / extra
# ----------------------------------------------------------------------
def test_to_playback_resource_passes_artist_id_extra():
    item = AudioItem(
        id="track-123",
        title="可播放曲目",
        artist="测试歌手",
        source=SourceType.LOCAL,
        content_type=ContentType.MUSIC,
        playable_url="file:///tmp/track.mp3",
        capabilities={Capability.PLAY},
        extra={"path": "/tmp/track.mp3", "size": 42},
    )
    resource = to_playback_resource(item)
    assert resource is not None
    assert resource.artist == "测试歌手"
    assert resource.id == "track-123"
    assert resource.extra == {"path": "/tmp/track.mp3", "size": 42}
    assert resource.extra is not item.extra  # 防御性拷贝


def test_to_playback_resource_non_playable_returns_none():
    item = AudioItem(
        id="x",
        title="不可播放",
        source=SourceType.NETEASE,
        content_type=ContentType.MUSIC,
        official_url="https://example.invalid/song",
        capabilities={Capability.SEARCH},
    )
    assert to_playback_resource(item) is None
