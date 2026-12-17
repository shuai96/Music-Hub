"""领域模型单元测试。"""

from core.domain.models import (
    Album,
    AudioFile,
    AudioItem,
    Audiobook,
    Capability,
    Chapter,
    ContentType,
    Episode,
    Favorite,
    PlaybackRecord,
    Playlist,
    Podcast,
    SourceType,
)


def _playable_item(**overrides):
    """构造一个默认可直接播放的 AudioItem。"""
    values = dict(
        id="t1",
        title="测试曲目",
        source=SourceType.NETEASE,
        content_type=ContentType.MUSIC,
        playable_url="https://example.com/a.mp3",
        capabilities={Capability.SEARCH, Capability.PLAY},
    )
    values.update(overrides)
    return AudioItem(**values)


def test_audio_item_can_play():
    item = _playable_item()
    assert item.can_play() is True


def test_audio_item_cannot_play_without_url():
    item = _playable_item(playable_url=None)
    assert item.can_play() is False


def test_audio_item_cannot_play_without_capability():
    item = _playable_item(capabilities={Capability.SEARCH})
    assert item.can_play() is False


def test_audio_item_needs_official_link():
    # 无法直接播放但有官方链接 -> 需要跳转
    item = _playable_item(
        playable_url=None,
        official_url="https://example.com/song",
    )
    assert item.needs_official_link() is True

    # 可直接播放 -> 不需要跳转
    assert _playable_item(official_url="https://example.com/song").needs_official_link() is False

    # 既无法播放也无官方链接 -> 不需要跳转
    assert _playable_item(playable_url=None).needs_official_link() is False


def test_audio_item_mutable_defaults_are_isolated():
    a = _playable_item()
    b = _playable_item()
    a.capabilities.add(Capability.DOWNLOAD)
    a.extra["k"] = "v"
    assert Capability.DOWNLOAD not in b.capabilities
    assert "k" not in b.extra


def test_audio_file_unchanged():
    audio = AudioFile(path="/tmp/a.mp3", title="a", extension="mp3", size=10)
    assert (audio.path, audio.title, audio.extension, audio.size) == (
        "/tmp/a.mp3",
        "a",
        "mp3",
        10,
    )


def test_supporting_models_construction():
    assert Album(id="al1", title="专辑").title == "专辑"
    assert Playlist(id="pl1", title="歌单").item_ids == []
    assert Podcast(id="p1", title="播客", rss_url="https://example.com/rss").rss_url.endswith("rss")
    assert Episode(id="e1", podcast_id="p1", title="分集").podcast_id == "p1"
    assert Audiobook(id="b1", title="有声书", author="作者").author == "作者"
    assert Chapter(id="c1", book_id="b1", title="章节", order=2).order == 2
    assert PlaybackRecord(item_id="t1", position_ms=100).position_ms == 100
    assert Favorite(item_id="t1", content_type=ContentType.MUSIC).source is SourceType.UNKNOWN
