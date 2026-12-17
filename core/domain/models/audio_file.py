
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AudioFile:
    """本地音频文件实体"""

    path: str
    title: str
    extension: str
    size: int

    @classmethod
    def from_path(cls, file_path: Path):
        return cls(
            path=str(file_path.resolve()),
            title=file_path.stem,
            extension=file_path.suffix.lower().lstrip("."),
            size=file_path.stat().st_size,
        )
