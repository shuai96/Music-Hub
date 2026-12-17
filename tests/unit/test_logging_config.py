"""日志配置单元测试：验证任意模块的日志都能落入文件、幂等且不重复。

全程无 GUI、无网络，仅使用 tmp_path + logging，不触碰真实日志目录。
"""

import logging

import pytest

from app.config import AppConfig
from app.logging_config import (
    _CONSOLE_HANDLER,
    _FILE_HANDLER,
    get_logger,
    get_log_file_path,
    setup_logging,
)


@pytest.fixture
def config(tmp_path):
    """指向临时目录的测试配置，避免污染用户真实日志。"""
    return AppConfig(
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        logs_dir=tmp_path / "logs",
        log_level="INFO",
    )


@pytest.fixture
def clean_logging():
    """快照并还原 logging 状态，移除本模块添加的 handler 与临时文件句柄。"""
    root = logging.getLogger()
    music = logging.getLogger("musichub")
    root_state = (root.level, list(root.handlers))
    music_state = (music.level, music.propagate, list(music.handlers))

    yield

    for logger in (root, music):
        for handler in list(logger.handlers):
            if handler.name in (_CONSOLE_HANDLER, _FILE_HANDLER):
                logger.removeHandler(handler)
                handler.close()

    root.setLevel(root_state[0])
    root.handlers = root_state[1]
    music.setLevel(music_state[0])
    music.propagate = music_state[1]
    music.handlers = music_state[2]


def _flush_root_handlers():
    """只 flush 根 handler，不调用 logging.shutdown() 以免影响 pytest 自己的 handler。"""
    for handler in logging.getLogger().handlers:
        handler.flush()


def _count_named_handlers(logger, name):
    return [h for h in logger.handlers if h.name == name]


# ----------------------------------------------------------------------
# 核心目标
# ----------------------------------------------------------------------
def test_arbitrary_and_musichub_loggers_reach_logfile(clean_logging, config):
    setup_logging(config)
    log_file = get_log_file_path(config)
    assert log_file.exists()

    # 非 musichub 命名空间：旧实现下这类日志到不了文件。
    logging.getLogger("providers.some.adapter").warning("HELLO_MARKER")
    # get_logger 产生的 musichub.* 子 logger。
    get_logger("x").info("MUSICHUB_MARKER")

    _flush_root_handlers()
    content = log_file.read_text(encoding="utf-8")

    assert "HELLO_MARKER" in content
    assert "MUSICHUB_MARKER" in content


def test_single_record_not_duplicated(clean_logging, config):
    setup_logging(config)
    log_file = get_log_file_path(config)

    get_logger("dup").warning("DUP_MARKER")
    _flush_root_handlers()
    content = log_file.read_text(encoding="utf-8")

    assert content.count("DUP_MARKER") == 1


# ----------------------------------------------------------------------
# 幂等性
# ----------------------------------------------------------------------
def test_setup_logging_twice_does_not_duplicate_handlers(clean_logging, config):
    root = logging.getLogger()
    music = logging.getLogger("musichub")

    setup_logging(config)
    assert len(_count_named_handlers(root, _FILE_HANDLER)) == 1
    assert len(_count_named_handlers(root, _CONSOLE_HANDLER)) == 1
    assert _count_named_handlers(music, _FILE_HANDLER) == []

    setup_logging(config)
    assert len(_count_named_handlers(root, _FILE_HANDLER)) == 1
    assert len(_count_named_handlers(root, _CONSOLE_HANDLER)) == 1
    assert _count_named_handlers(music, _FILE_HANDLER) == []


def test_setup_logging_with_new_logs_dir_redirects_file(clean_logging, config, tmp_path):
    """配置变更（logs_dir 改变）时，文件 handler 指向新路径且仍只有一份。"""
    setup_logging(config)

    new_config = AppConfig(
        data_dir=tmp_path / "data2",
        config_dir=tmp_path / "config2",
        logs_dir=tmp_path / "logs2",
        log_level="INFO",
    )
    setup_logging(new_config)

    root = logging.getLogger()
    assert len(_count_named_handlers(root, _FILE_HANDLER)) == 1
    assert get_log_file_path(new_config).exists()


# ----------------------------------------------------------------------
# get_logger 向后兼容
# ----------------------------------------------------------------------
def test_get_logger_naming(clean_logging):
    assert get_logger() is logging.getLogger("musichub")
    assert get_logger("musichub") is logging.getLogger("musichub")
    assert get_logger("bootstrap") is logging.getLogger("musichub.bootstrap")
    assert get_logger("musichub.bootstrap") is logging.getLogger("musichub.bootstrap")
