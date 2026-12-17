"""首页：欢迎横幅 + 内容分类入口 + 最近播放概览。"""

from PySide6.QtWidgets import (
    QLabel,
    QFrame,
    QGridLayout,
    QVBoxLayout,
    QHBoxLayout,
)

from PySide6.QtCore import Signal, Qt

from core.services.history_service import HistoryService
from core.services.local_library_service import LocalLibraryService
from ui.pages.base_page import BasePage


class HomePage(BasePage):
    """首页；最近播放信息在注入历史服务时读取真实记录。"""

    navigate_requested = Signal(str)

    def __init__(
        self,
        history_service: HistoryService | None = None,
        local_library_service: LocalLibraryService | None = None,
    ):
        super().__init__("首页")
        self.history_service = history_service
        self.local_library_service = local_library_service
        self.init_ui()
        self.refresh_recent()

    def init_ui(self):
        # ---- 欢迎横幅 ----
        hero = QFrame()
        hero.setObjectName("hero_card")
        hero.setMinimumHeight(148)

        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(28, 20, 28, 20)
        hero_layout.setSpacing(12)

        hero_text = QVBoxLayout()
        hero_text.setSpacing(8)

        welcome = QLabel("欢迎来到 MusicHub")
        welcome.setObjectName("hero_title")

        subtitle = QLabel("音乐、有声书与播客，在一个地方管理。")
        subtitle.setObjectName("hero_subtitle")

        hint = QLabel("从下方分类开始，或用顶部搜索框发现你想听的声音。")
        hint.setObjectName("description")
        hint.setStyleSheet("color: #c7d2fe;")

        hero_text.addStretch()
        hero_text.addWidget(welcome)
        hero_text.addWidget(subtitle)
        hero_text.addWidget(hint)
        hero_text.addStretch()

        glyph = QLabel("♫")
        glyph.setObjectName("hero_glyph")
        glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hero_layout.addLayout(hero_text, 1)
        hero_layout.addWidget(glyph)
        self.layout.addWidget(hero)

        # ---- 内容分类 ----
        self.add_section_title("探索内容")

        grid = QGridLayout()
        grid.setSpacing(16)

        categories = [
            ("音乐", "music", "探索和管理你的音乐", "♫"),
            ("有声书", "audiobook", "管理书籍和收听进度", "▤"),
            ("播客", "podcast", "订阅和收听播客节目", "◉"),
        ]

        for index, (name, page_id, description, icon) in enumerate(categories):
            grid.addWidget(
                self._create_category_card(name, page_id, description, icon),
                0,
                index,
            )

        self.layout.addLayout(grid)

        # ---- 最近播放 ----
        self.add_section_title("最近播放")

        recent_card = QFrame()
        recent_card.setObjectName("recent_card")
        recent_layout = QHBoxLayout(recent_card)
        recent_layout.setContentsMargins(18, 16, 18, 16)
        recent_layout.setSpacing(14)

        recent_icon = QLabel("◷")
        recent_icon.setObjectName("card_icon")
        recent_icon.setFixedWidth(34)

        self.recent_label = QLabel("暂无播放记录，导入本地音频后即可开始。")
        self.recent_label.setObjectName("description")
        self.recent_label.setWordWrap(True)

        recent_layout.addWidget(recent_icon)
        recent_layout.addWidget(self.recent_label, 1)

        self.layout.addWidget(recent_card)
        self.add_stretch()

    def _create_category_card(
        self, name: str, page_id: str, description: str, icon: str
    ) -> QFrame:
        """构造一张可点击的分类卡片。"""
        card = QFrame()
        card.setObjectName("category_card")
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setMinimumHeight(166)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 16)
        card_layout.setSpacing(6)

        icon_label = QLabel(icon)
        icon_label.setObjectName("card_icon")

        title = QLabel(name)
        title.setObjectName("card_title")

        desc = QLabel(description)
        desc.setObjectName("description")
        desc.setWordWrap(True)

        arrow = QLabel("→")
        arrow.setObjectName("card_arrow")
        arrow.setAlignment(Qt.AlignmentFlag.AlignRight)

        card_layout.addWidget(icon_label)
        card_layout.addWidget(title)
        card_layout.addWidget(desc)
        card_layout.addStretch()
        card_layout.addWidget(arrow)

        card.mousePressEvent = (
            lambda event, p=page_id:
            self.navigate_requested.emit(p)
        )
        return card

    def refresh_recent(self) -> None:
        """用最近几条历史记录更新概览；无服务或空历史时显示提示。"""
        records = (
            self.history_service.get_recent(limit=5)
            if self.history_service is not None
            else []
        )
        if not records:
            self.recent_label.setText("暂无播放记录，导入本地音频后即可开始。")
            return

        titles = []
        for record in records:
            name = record.item_id
            if self.local_library_service is not None:
                track = self.local_library_service.get_by_id(record.item_id)
                if track is not None and track.title:
                    name = track.title
            titles.append(name)
        self.recent_label.setText("最近播放：" + "、".join(titles))
