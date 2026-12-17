"""应用配置：基于 pydantic-settings，集中管理路径与运行参数。"""

from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_data_dir() -> Path:
    """默认数据目录（XDG 风格）。"""
    return Path.home() / ".local" / "share" / "musichub"


def _default_config_dir() -> Path:
    """默认配置目录（XDG 风格）。"""
    return Path.home() / ".config" / "musichub"


class AppConfig(BaseSettings):
    """MusicHub 全局配置，支持 .env 与 MUSICHUB_ 前缀的环境变量覆盖。"""

    model_config = SettingsConfigDict(
        env_prefix="MUSICHUB_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "MusicHub"
    data_dir: Path = Field(default_factory=_default_data_dir)
    config_dir: Path = Field(default_factory=_default_config_dir)
    database_path: Path | None = None
    cache_dir: Path | None = None
    covers_dir: Path | None = None
    downloads_dir: Path | None = None
    logs_dir: Path | None = None
    log_level: str = "INFO"
    first_run: bool = True
    # Jamendo 免费 API client id，可通过 MUSICHUB_JAMENDO_CLIENT_ID 环境变量或 .env 设置。
    jamendo_client_id: str = ""

    @model_validator(mode="after")
    def _derive_paths(self) -> "AppConfig":
        """未显式配置的子路径均由 data_dir 派生。"""
        if self.database_path is None:
            self.database_path = self.data_dir / "musichub.db"
        if self.cache_dir is None:
            self.cache_dir = self.data_dir / "cache"
        if self.covers_dir is None:
            self.covers_dir = self.data_dir / "covers"
        if self.downloads_dir is None:
            self.downloads_dir = self.data_dir / "downloads"
        if self.logs_dir is None:
            self.logs_dir = self.data_dir / "logs"
        return self

    def ensure_directories(self) -> None:
        """创建所有需要的目录（已存在则跳过）。"""
        directories = (
            self.data_dir,
            self.config_dir,
            self.cache_dir,
            self.covers_dir,
            self.downloads_dir,
            self.logs_dir,
        )
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)


_config: AppConfig | None = None


def get_config() -> AppConfig:
    """返回全局配置单例，首次调用时加载。"""
    global _config
    if _config is None:
        _config = AppConfig()
    return _config
