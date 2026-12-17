"""侧边导航栏：品牌区 + 分组导航 + 底部设置，保持现有页面 ID 与信号不变。"""

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame,
)


class Sidebar(QWidget):

    page_changed = Signal(str)

    # 各页面对应的 Unicode 图形图标（无外部图片资源）。
    ICONS = {
        "home": "⌂",
        "music": "♫",
        "now_playing": "♪",
        "audiobook": "▤",
        "podcast": "◉",
        "favorites": "♥",
        "history": "◷",
        "playlists": "▦",
        "charts": "★",
        "settings": "⚙",
    }

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(224)

        self.buttons = {}
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 24, 14, 18)
        layout.setSpacing(4)

        # ---- 品牌区 ----
        brand = QWidget()
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(10, 0, 10, 0)
        brand_layout.setSpacing(8)

        mark = QLabel("◆")
        mark.setObjectName("logo_mark")
        logo = QLabel("MusicHub")
        logo.setObjectName("logo")
        brand_layout.addWidget(mark)
        brand_layout.addWidget(logo)
        brand_layout.addStretch()

        layout.addWidget(brand)

        tagline = QLabel("让每一段声音都井井有条")
        tagline.setObjectName("logo_tagline")
        tagline.setContentsMargins(10, 2, 0, 0)
        layout.addWidget(tagline)

        layout.addSpacing(26)

        # ---- 发现分组 ----
        self._add_section_label(layout, "发现")
        self.add_menu(layout, "首页", "home")
        self.add_menu(layout, "音乐", "music")
        self.add_menu(layout, "有声书", "audiobook")
        self.add_menu(layout, "播客", "podcast")
        self.add_menu(layout, "榜单", "charts")

        layout.addSpacing(18)

        # ---- 音乐库分组 ----
        self._add_section_label(layout, "我的音乐库")
        self.add_menu(layout, "正在播放", "now_playing")
        self.add_menu(layout, "我的收藏", "favorites")
        self.add_menu(layout, "播放历史", "history")
        self.add_menu(layout, "我的歌单", "playlists")

        layout.addStretch()

        # ---- 底部：设置 + 版本信息 ----
        self.add_menu(layout, "设置", "settings")

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
        line.setStyleSheet("background:#262b39; border:none;")
        layout.addSpacing(10)
        layout.addWidget(line)
        layout.addSpacing(8)

        footer = QLabel("MusicHub  ·  v1.0")
        footer.setObjectName("sidebar_footer")
        layout.addWidget(footer)

        self.set_active("home")

    def _add_section_label(self, layout, text: str):
        label = QLabel(text)
        label.setObjectName("menu_title")
        layout.addWidget(label)

    def add_menu(self, layout, text, page_id, icon: str | None = None):
        button = QPushButton(f"  {icon or self.ICONS.get(page_id, '•')}   {text}")
        button.setObjectName("nav_button")
        button.setCursor(Qt.CursorShape.PointingHandCursor)

        button.clicked.connect(
            lambda checked=False, p=page_id: self.select_page(p)
        )

        self.buttons[page_id] = button
        layout.addWidget(button)

    def select_page(self, page_id):
        self.set_active(page_id)
        self.page_changed.emit(page_id)

    def set_active(self, page_id):
        for key, button in self.buttons.items():
            button.setProperty(
                "active", key == page_id
            )
            button.style().unpolish(button)
            button.style().polish(button)
