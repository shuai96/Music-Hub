"""新音源（Jamendo / LibriVox）与榜单页的最终集成测试。

全程 offscreen、内存 SQLite、无真实网络、无真实播放、不调用 ``app.exec()``。
沿用 ``test_ui_integration.py`` 的夹具约定。
"""

import os

# 必须在导入 PySide6 之前设定，确保无显示环境下也能构造 QApplication
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine

from app.config import AppConfig
from app.lifecycle import AppContext, ApplicationLifecycle
from core.domain.enums import SourceType
from infrastructure.database import Database
from providers.jamendo import JamendoProvider
from providers.librivox import LibriVoxProvider
from ui.components.sidebar import Sidebar
from ui.main_window import MainWindow
from ui.pages.charts_page import ChartsPage


# ----------------------------------------------------------------------
# 公共夹具 / 辅助
# ----------------------------------------------------------------------
@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def config(tmp_path):
    return AppConfig(
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        log_level="ERROR",
    )


@pytest.fixture
def memory_db():
    """内存 SQLite 引擎，装配过程完全不触碰真实数据库文件。"""
    return Database(engine=create_engine("sqlite://"))


def _start(config, memory_db):
    """构造并启动一套离线生命周期，返回 ``(lifecycle, context)``。"""
    lifecycle = ApplicationLifecycle(config, database=memory_db)
    return lifecycle, lifecycle.startup()


def _no_charts(monkeypatch):
    """屏蔽 Jamendo 榜单网络请求，令榜单页在测试中安全降级为空。"""
    monkeypatch.setattr(JamendoProvider, "get_charts", lambda self, limit=20: [])


ALL_SEVEN = {
    SourceType.LOCAL,
    SourceType.NETEASE,
    SourceType.QQ_MUSIC,
    SourceType.JAMENDO,
    SourceType.LIBRIVOX,
    SourceType.INTERNET_ARCHIVE,
    SourceType.WIKIMEDIA,
}


# ----------------------------------------------------------------------
# 1. 生命周期注册全部 7 个提供方
# ----------------------------------------------------------------------
def test_startup_registers_all_seven_providers(qt_app, config, memory_db):
    lifecycle, context = _start(config, memory_db)
    try:
        assert isinstance(context, AppContext)
        assert len(context.search_service.registry.all()) == 7
        assert set(context.providers) == ALL_SEVEN
        assert SourceType.JAMENDO in context.providers
        assert SourceType.LIBRIVOX in context.providers
        assert isinstance(context.providers[SourceType.JAMENDO], JamendoProvider)
        assert isinstance(context.providers[SourceType.LIBRIVOX], LibriVoxProvider)
    finally:
        lifecycle.shutdown()


# ----------------------------------------------------------------------
# 2. Jamendo 的可用性由注入的 client id 决定（始终注册）
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "client_id, expected",
    [("", False), ("fake-jamendo-id", True)],
)
def test_jamendo_registered_regardless_of_client_id(
    qt_app, tmp_path, memory_db, client_id, expected
):
    config = AppConfig(
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        jamendo_client_id=client_id,
        log_level="ERROR",
    )
    lifecycle, context = _start(config, memory_db)
    try:
        provider = context.providers[SourceType.JAMENDO]
        assert isinstance(provider, JamendoProvider)
        # 无论有无 key 都已注册到注册表。
        assert context.search_service.registry.get(SourceType.JAMENDO) is provider
        assert provider.is_available() is expected
    finally:
        lifecycle.shutdown()


def test_librivox_is_available(qt_app, config, memory_db):
    lifecycle, context = _start(config, memory_db)
    try:
        provider = context.providers[SourceType.LIBRIVOX]
        assert isinstance(provider, LibriVoxProvider)
        assert provider.is_available() is True
    finally:
        lifecycle.shutdown()


# ----------------------------------------------------------------------
# 3. MainWindow 注册 charts 页，侧边栏含“榜单”导航并可发出信号
# ----------------------------------------------------------------------
def test_main_window_registers_charts_page_and_sidebar_entry(
    qt_app, config, memory_db, monkeypatch
):
    _no_charts(monkeypatch)  # 避免构造榜单页时发起真实网络请求
    lifecycle, context = _start(config, memory_db)
    try:
        window = MainWindow(context)

        # 页面已注册并持有提供方与播放器。
        assert "charts" in window.page_index
        page = window._pages["charts"]
        assert isinstance(page, ChartsPage)
        # providers 属性每次访问都会构造新字典，故比较内容而非身份。
        assert page.providers == context.providers
        assert page.player is context.player

        # 侧边栏包含“榜单”菜单，点击后发出 "charts" 并切换页面。
        sidebar = window.sidebar
        assert isinstance(sidebar, Sidebar)
        assert "charts" in sidebar.buttons
        button = sidebar.buttons["charts"]
        assert "榜单" in button.text()

        emitted = []
        sidebar.page_changed.connect(lambda page_id: emitted.append(page_id))
        button.click()
        assert emitted == ["charts"]
        assert window.pages.currentIndex() == window.page_index["charts"]
    finally:
        lifecycle.shutdown()


# ----------------------------------------------------------------------
# 4. 榜单页在真实上下文中拿到 providers / player 且空数据下安全降级
# ----------------------------------------------------------------------
def test_charts_page_from_context_gets_providers_and_player(
    qt_app, config, memory_db, monkeypatch
):
    _no_charts(monkeypatch)
    lifecycle, context = _start(config, memory_db)
    try:
        page = ChartsPage(context.providers, context.player)
        assert page.providers == context.providers
        assert page.providers[SourceType.JAMENDO] is context.providers[SourceType.JAMENDO]
        assert page.player is context.player
        # 无榜单数据时给出友好提示而不抛异常。
        assert page.rows == []
        assert "暂无" in page.status_label.text()
    finally:
        lifecycle.shutdown()
