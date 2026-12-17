"""本地歌词读取服务（框架无关，不含 Qt，不访问网络）。

仅从本地 .lrc 旁文件与音频内嵌 ID3 歌词（USLT/SYLT）读取歌词，不抓取任何网络歌词接口、不绕过版权保护。

设计要点：
- 只处理用户本地已有的歌词文件（与音频同目录、同主名的 .lrc）与音频内嵌标签；
- 任何文件/解析错误都只记录日志并返回空结果，绝不把异常抛给 UI。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

logger = logging.getLogger(__name__)

__all__ = ["LyricLine", "parse_lrc", "load_lyrics_for_path", "LyricsService"]


@dataclass(frozen=True)
class LyricLine:
    """一行同步歌词：``time_ms`` 为相对音频开始的毫秒偏移。"""

    time_ms: int
    text: str


# LRC 时间戳，例如 [00:12.00] / [00:12.500] / [01:05:30]（秒可用 : 或 . 分隔小数）
_TIMESTAMP_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def _timestamp_to_ms(match: re.Match[str]) -> int:
    """把一个时间戳匹配转换为毫秒（含负数钳制）。"""
    minutes = int(match.group(1))
    seconds = int(match.group(2))
    fraction = match.group(3)
    millis = int(fraction.ljust(3, "0")[:3]) if fraction else 0
    return max(0, minutes * 60_000 + seconds * 1000 + millis)


def parse_lrc(text: str) -> list[LyricLine]:
    """解析 LRC 文本为按时间升序排列的歌词行。

    - 支持每行多个时间戳 ``[00:12.00][00:24.00]歌词``；
    - 跳过 ``[ar:...]``/``[ti:...]``/``[al:...]``/``[by:...]``/``[offset:...]`` 等元数据标签；
    - 跳过空文本行；对 BOM 与 CRLF 容错；返回稳定排序的列表。
    """
    if not text:
        return []

    results: list[LyricLine] = []
    for line in text.lstrip("\ufeff").splitlines():
        matches = list(_TIMESTAMP_RE.finditer(line))
        if not matches:
            continue
        # 歌词正文取最后一个时间戳之后的全部内容（标准 LRC 中时间戳均在行首）。
        lyric = line[matches[-1].end() :].strip()
        if not lyric:
            continue
        for match in matches:
            results.append(LyricLine(_timestamp_to_ms(match), lyric))

    results.sort(key=lambda item: item.time_ms)  # Python 排序稳定
    return results


def _to_local_path(path: str | Path) -> Path | None:
    """把文件路径或 ``file://`` URI 转换为本地 Path；非本地路径返回 None。"""
    raw = Path(path).as_posix() if isinstance(path, Path) else str(path)
    try:
        parsed = urlparse(raw)
    except ValueError:
        parsed = None

    if parsed is not None and parsed.scheme == "file":
        return Path(url2pathname(unquote(parsed.path)))
    # 单字母 scheme 视为 Windows 盘符（在 posix 上按普通路径处理）；
    # 其它非空 scheme（http/https/...）视为网络地址，拒绝读取。
    if parsed is not None and parsed.scheme and len(parsed.scheme) > 1:
        return None
    return Path(raw)


def _read_text(path: Path) -> str:
    """以 UTF-8(sig) 读取文本，失败时回退 gb18030，最终以替换字符容错。"""
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
        except OSError:
            return ""
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _sidecar_candidates(local: Path):
    """按优先级生成同目录、同主名的 .lrc 旁文件候选路径。"""
    stem = local.stem
    parent = local.parent
    for ext in (".lrc", ".LRC", ".Lrc"):
        yield parent / f"{stem}{ext}"


def _lines_from_uslt(tags: object) -> list[LyricLine]:
    """从内嵌 USLT（非同步歌词）帧提取歌词。"""
    try:
        frames = tags.getall("USLT")  # type: ignore[attr-defined]
    except Exception:
        return []
    for frame in frames:
        raw = getattr(frame, "text", "")
        if isinstance(raw, (list, tuple)):
            raw = raw[0] if raw else ""
        if not isinstance(raw, str) or not raw.strip():
            continue
        lines = parse_lrc(raw)
        if not lines:
            # 非 LRC 格式的纯文本：作为一行 0 时刻歌词。
            lines = [LyricLine(0, raw.strip())]
        return lines
    return []


def _lines_from_sylt(tags: object) -> list[LyricLine]:
    """从内嵌 SYLT（同步歌词）帧提取带时间的歌词。"""
    try:
        frames = tags.getall("SYLT")  # type: ignore[attr-defined]
    except Exception:
        return []

    lines: list[LyricLine] = []
    for frame in frames:
        raw = getattr(frame, "text", None)
        if not raw:
            continue
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                text, when = item[0], item[1]
            else:
                text = getattr(item, "text", "")
                when = getattr(item, "time", 0)
            if not isinstance(text, str) or not text.strip():
                continue
            try:
                time_ms = int(when)
            except (TypeError, ValueError):
                time_ms = 0
            lines.append(LyricLine(max(0, time_ms), text.strip()))
    lines.sort(key=lambda item: item.time_ms)
    return lines


def load_lyrics_for_path(path: str | Path) -> list[LyricLine]:
    """读取指定音频的歌词：优先本地 .lrc 旁文件，其次内嵌 ID3 歌词。

    非本地路径、文件缺失、损坏或解析失败均只记录日志并返回空列表。
    """
    local = _to_local_path(path)
    if local is None:
        return []

    # 1) 本地 .lrc 旁文件（同目录、同主名）
    for sidecar in _sidecar_candidates(local):
        if not sidecar.is_file():
            continue
        try:
            lines = parse_lrc(_read_text(sidecar))
        except Exception as exc:  # 容错：任何解析异常都退化为空
            logger.warning("解析 LRC 旁文件失败 %s: %s", sidecar, exc)
            continue
        if lines:
            return lines

    # 2) 音频内嵌 ID3 歌词（优先有精确时间的 SYLT）
    try:
        from mutagen import File as MutagenFile
    except ImportError:
        logger.warning("mutagen 未安装，无法读取内嵌歌词: %s", local)
        return []

    try:
        audio = MutagenFile(str(local))
    except Exception as exc:
        logger.warning("读取音频内嵌歌词失败 %s: %s", local, exc)
        return []

    if audio is None:
        return []
    tags = getattr(audio, "tags", None)
    if not tags:
        return []

    lines = _lines_from_sylt(tags)
    if lines:
        return lines
    return _lines_from_uslt(tags)


class LyricsService:
    """歌词读取服务，供 UI 工作线程调用的简单封装。"""

    def load(self, resource: object) -> list[LyricLine]:
        """从播放资源的 ``extra['path']``（或 url）读取歌词。"""
        extra = getattr(resource, "extra", None) or {}
        path = extra.get("path") if isinstance(extra, dict) else None
        if not path:
            path = getattr(resource, "url", "")
        if not path:
            return []
        return load_lyrics_for_path(path)
