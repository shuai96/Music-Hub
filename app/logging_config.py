"""日志配置：控制台输出 + 按大小轮转的文件日志。

策略（单一处理点）
------------------
所有 handler 都只挂在**根 logger** 上，不在 ``"musichub"`` 或其子 logger
上挂任何 handler。原因：项目里的模块普遍使用 ``logging.getLogger(__name__)``，
产生的名字（如 ``providers.librivox.adapter``）并不是 ``"musichub"`` 的子节点，
只有当 handler 位于根 logger 时，这些记录才能沿层级传播到文件里。

- 根 logger 设置配置里的级别，并承载唯一的控制台/文件 handler。
- ``"musichub"`` logger 保持 ``propagate=True`` 且不带自有 handler，
  因此 ``get_logger(...)`` 产生的记录会传播到根 handler，只输出一次。
- 旧版本曾把同名 handler 挂在 ``"musichub"`` 上并关闭传播；本模块在每次
  ``setup_logging`` 时会先清除这些遗留 handler，避免重复行并兼容升级场景。

重复调用 ``setup_logging`` 是幂等的：先移除并关闭本模块拥有的 handler，
再重新创建，因此既不会累加，也能在配置变更（如 logs_dir 改变）时指向新文件。
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import AppConfig, get_config

_LOGGER_NAME = "musichub"
_CONSOLE_HANDLER = "musichub_console"
_FILE_HANDLER = "musichub_file"
_LOG_FILE_NAME = "musichub.log"
_OWNED_HANDLERS = frozenset({_CONSOLE_HANDLER, _FILE_HANDLER})
_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _resolve_level(config: AppConfig) -> int:
    """把配置里的 log_level 解析为 logging 级别常量，非法值回退到 INFO。"""
    level = getattr(logging, str(config.log_level).upper(), logging.INFO)
    return level if isinstance(level, int) else logging.INFO


def _detach_owned_handlers(logger: logging.Logger) -> None:
    """移除并关闭 ``logger`` 上由本模块创建的 handler（按名字识别）。"""
    for handler in list(logger.handlers):
        if handler.name in _OWNED_HANDLERS:
            logger.removeHandler(handler)
            handler.close()


def get_log_file_path(config: AppConfig | None = None) -> Path:
    """返回当前日志文件路径；目录不存在时才创建对应目录。"""
    config = config or get_config()
    return Path(config.logs_dir) / _LOG_FILE_NAME


def setup_logging(config: AppConfig | None = None) -> logging.Logger:
    """根据配置初始化根 logger，重复调用不会累加 handler。

    返回 ``"musichub"`` logger 以保持向后兼容（调用方会记录启动信息等）。
    该 logger 不带自有 handler、``propagate=True``，其记录经由根 logger 输出。
    """
    config = config or get_config()
    config.ensure_directories()

    level = _resolve_level(config)
    formatter = logging.Formatter(_FORMAT, datefmt=_DATE_FORMAT)

    root = logging.getLogger()
    music_logger = logging.getLogger(_LOGGER_NAME)

    # 先清除本模块拥有的 handler：既保证幂等，也迁移旧版本挂在 musichub 上的 handler。
    _detach_owned_handlers(root)
    _detach_owned_handlers(music_logger)

    # musichub 及其子 logger 不挂 handler，仅向上传播，避免重复输出。
    music_logger.setLevel(level)
    music_logger.propagate = True

    root.setLevel(level)

    console = logging.StreamHandler()
    console.name = _CONSOLE_HANDLER
    console.setFormatter(formatter)
    console.setLevel(level)
    root.addHandler(console)

    log_file = get_log_file_path(config)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.name = _FILE_HANDLER
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)
    root.addHandler(file_handler)

    return music_logger


def get_logger(name: str | None = None) -> logging.Logger:
    """获取 musichub 命名空间下的子日志器（兼容既有调用）。

    - ``get_logger()``/``get_logger("musichub")`` -> ``musichub``
    - ``get_logger("bootstrap")`` -> ``musichub.bootstrap``
    - 已带 ``musichub.`` 前缀的名字原样返回，避免 ``musichub.musichub.*``。
    """
    if not name or name == _LOGGER_NAME:
        return logging.getLogger(_LOGGER_NAME)
    if name.startswith(f"{_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{_LOGGER_NAME}.{name}")
