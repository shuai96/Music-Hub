"""应用启动装配：初始化配置/日志/生命周期，创建 Qt 应用与主窗口。"""

import sys
import types
import logging

from PySide6.QtWidgets import QApplication

from app.config import AppConfig, get_config
from app.lifecycle import AppContext, ApplicationLifecycle
from app.logging_config import get_logger
from infrastructure.database import Database
from ui.main_window import MainWindow

_lifecycle: ApplicationLifecycle | None = None


def _install_excepthook() -> None:
    """安装全局异常钩子，记录未捕获异常后再交给默认钩子。"""
    logger = get_logger("bootstrap")

    def _excepthook(
        exc_type: type[BaseException],
        exc: BaseException,
        tb: types.TracebackType | None,
    ) -> None:
        logger.critical("未捕获异常", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = _excepthook


def create_application(config: AppConfig | None = None) -> QApplication:
    """创建 Qt 应用实例（须在构造任何 QObject/播放器之前）。"""
    app = QApplication.instance()

    if app is None:
        app = QApplication([])

    config = config or get_config()
    app.setApplicationName(config.app_name)
    app.setOrganizationName("MusicHub")

    return app


def create_main_window(context: AppContext) -> MainWindow:
    """用装配好的上下文创建主窗口。"""
    return MainWindow(context)


def bootstrap(
    database: Database | None = None,
    config: AppConfig | None = None,
):
    """
    应用启动装配入口。

    先创建 ``QApplication``（播放器依赖它），再运行生命周期装配出共享
    上下文并注入主窗口。数据库与播放器均在 startup 阶段完成，构造过程
    不发任何网络请求、不触发真实播放。

    :param database: 可选的数据库实例（测试用内存库），透传给生命周期。
    :param config: 可选应用配置，缺省取全局单例。
    :returns: ``(app, window)`` 二元组。
    """
    global _lifecycle

    config = config or get_config()

    # 播放器内含 QObject（QMediaPlayer/QAudioOutput），必须先有 QApplication。
    app = create_application(config)

    _lifecycle = ApplicationLifecycle(config, database=database)
    context = _lifecycle.startup()
    _install_excepthook()

    logger: logging.Logger = get_logger("bootstrap")
    logger.info("正在创建 Qt 应用与主窗口")

    window = create_main_window(context)

    return app, window
