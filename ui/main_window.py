"""主窗口：组织侧边栏、搜索栏、页面容器与播放条，并注入后端服务。"""

from pathlib import Path

from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QLineEdit,
    QLabel,
    QStackedWidget,
)
from PySide6.QtCore import QTimer

from app.lifecycle import AppContext, ApplicationLifecycle
from ui.components.sidebar import Sidebar
from ui.components.player_bar import PlayerBar

from ui.pages.home_page import HomePage
from ui.pages.music_page import MusicPage
from ui.pages.audiobook_page import AudiobookPage
from ui.pages.podcast_page import PodcastPage
from ui.pages.base_page import BasePage
from ui.pages.search_page import SearchPage
from ui.pages.favorites_page import FavoritesPage
from ui.pages.history_page import HistoryPage
from ui.pages.charts_page import ChartsPage
from ui.pages.settings_page import SettingsPage
from ui.pages.now_playing_page import NowPlayingPage


class MainWindow(QMainWindow):
    """接收共享上下文并把后端能力接入各页面。"""

    SEARCH_DEBOUNCE_MS = 350

    def __init__(self, context: AppContext | None = None):
        super().__init__()

        if context is None:
            # 兼容直接构造：自行装配一套默认上下文（要求 QApplication 已存在）。
            self._lifecycle = ApplicationLifecycle()
            context = self._lifecycle.startup()

        self.context = context
        self.local_library_service = context.local_library_service
        self.player = context.player

        self.setWindowTitle("MusicHub")
        self.resize(1400, 900)
        self.setMinimumSize(1000, 650)

        self.page_index = {}
        self.init_ui()
        self.load_style()

    def init_ui(self):
        root = QWidget()
        root.setObjectName("central_widget")
        self.setCentralWidget(root)

        main_layout = QHBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.sidebar = Sidebar()
        main_layout.addWidget(self.sidebar)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # 顶部搜索栏 + 用户区
        header = QWidget()
        header.setObjectName("header")
        header.setFixedHeight(72)

        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(28, 0, 28, 0)
        header_layout.setSpacing(16)

        # 搜索框：图标 + 无边框输入，外层容器提供边框与圆角。
        search_box = QFrame()
        search_box.setObjectName("search_box")
        search_box.setFixedWidth(440)
        search_box.setFixedHeight(38)

        search_box_layout = QHBoxLayout(search_box)
        search_box_layout.setContentsMargins(12, 0, 12, 0)
        search_box_layout.setSpacing(8)

        search_icon = QLabel("⌕")
        search_icon.setObjectName("search_icon")

        self.search_input = QLineEdit()
        self.search_input.setObjectName("header_search")
        self.search_input.setPlaceholderText(
            "搜索音乐、有声书、播客..."
        )

        search_box_layout.addWidget(search_icon)
        search_box_layout.addWidget(self.search_input)

        header_layout.addWidget(search_box)
        header_layout.addStretch()

        # 用户区：头像 + 名称 + 下拉箭头
        user_area = QWidget()
        user_layout = QHBoxLayout(user_area)
        user_layout.setContentsMargins(0, 0, 0, 0)
        user_layout.setSpacing(10)

        avatar = QLabel("M")
        avatar.setObjectName("avatar")
        avatar.setFixedSize(32, 32)

        user_name = QLabel("个人中心")
        user_name.setObjectName("user_name")

        chevron = QLabel("⌄")
        chevron.setObjectName("user_chevron")

        user_layout.addWidget(avatar)
        user_layout.addWidget(user_name)
        user_layout.addWidget(chevron)

        header_layout.addWidget(user_area)

        right_layout.addWidget(header)

        # 页面容器
        self.pages = QStackedWidget()
        right_layout.addWidget(self.pages, 1)

        # 底部播放器
        self.player_bar = PlayerBar(self.player)
        right_layout.addWidget(self.player_bar)

        main_layout.addWidget(right_widget, 1)

        self.register_pages()

        self.sidebar.page_changed.connect(self.switch_page)
        self.player_bar.open_now_playing.connect(
            lambda: self.switch_page("now_playing")
        )

        # 搜索：回车立即搜索，输入变化经防抖后触发。
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self.on_search_return_pressed)
        self.search_input.returnPressed.connect(self.on_search_return_pressed)
        self.search_input.textChanged.connect(self.on_search_text_changed)

        self.switch_page("home")

    def register_pages(self):
        context = self.context

        self.search_page = SearchPage(
            context.search_service,
            self.player,
            context.providers,
        )
        pages = {
            "home": HomePage(
                context.history_service, self.local_library_service
            ),
            "music": MusicPage(self.local_library_service, self.player),
            "audiobook": AudiobookPage(),
            "podcast": PodcastPage(),
            "favorites": FavoritesPage(
                context.favorite_service, self.local_library_service
            ),
            "history": HistoryPage(
                context.history_service, self.local_library_service
            ),
            "playlists": BasePage("我的歌单"),
            "settings": SettingsPage(context.config),
            "search": self.search_page,
            "charts": ChartsPage(context.providers, self.player),
            "now_playing": NowPlayingPage(self.player),
        }
        self._pages = pages

        for page_id, page in pages.items():
            self.page_index[page_id] = self.pages.addWidget(page)

        pages["home"].navigate_requested.connect(self.switch_page)

    # ------------------------------------------------------------------
    # 搜索栏
    # ------------------------------------------------------------------
    def on_search_text_changed(self, text: str):
        """输入变化时重置防抖计时器。"""
        self._search_timer.start(self.SEARCH_DEBOUNCE_MS)

    def on_search_return_pressed(self):
        """回车或防抖到期时执行搜索并显示结果页。"""
        self._search_timer.stop()
        self.show_search_results(self.search_input.text())

    def show_search_results(self, keyword: str):
        """刷新搜索结果并切换到结果页。"""
        if not (keyword or "").strip():
            return
        self.search_page.perform_search(keyword)
        self.switch_page("search")

    # ------------------------------------------------------------------
    # 页面切换 / 样式
    # ------------------------------------------------------------------
    def switch_page(self, page_id: str):
        if page_id not in self.page_index:
            return

        self.pages.setCurrentIndex(self.page_index[page_id])
        self.sidebar.set_active(page_id)

    def load_style(self):
        style_path = (
            Path(__file__).parent
            / "styles"
            / "dark.qss"
        )

        if style_path.exists():
            self.setStyleSheet(
                style_path.read_text(encoding="utf-8")
            )
