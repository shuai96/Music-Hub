"""收藏页面：列出已收藏条目并支持移除。"""

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
)

from core.services.favorite_service import FavoriteService
from core.services.local_library_service import LocalLibraryService
from ui.pages.base_page import BasePage


class FavoritesPage(BasePage):
    """展示 :class:`FavoriteService` 中的收藏记录。"""

    def __init__(
        self,
        favorite_service: FavoriteService,
        local_library_service: LocalLibraryService | None = None,
    ):
        super().__init__("我的收藏")
        self.favorite_service = favorite_service
        self.local_library_service = local_library_service
        self._favorites = []

        self.add_description("你收藏的曲目会集中显示在这里。")

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.refresh_btn = QPushButton("↻  刷新")
        self.remove_btn = QPushButton("✕  移除选中")

        self.refresh_btn.setObjectName("toolbar_button")
        self.remove_btn.setObjectName("toolbar_button")

        self.refresh_btn.clicked.connect(self.refresh_list)
        self.remove_btn.clicked.connect(self.remove_selected)
        actions.addWidget(self.refresh_btn)
        actions.addWidget(self.remove_btn)
        actions.addStretch()
        self.layout.addLayout(actions)

        self.count_label = QLabel("共 0 项收藏")
        self.count_label.setObjectName("section_title")
        self.layout.addWidget(self.count_label)

        self.empty_hint = QLabel("还没有收藏，在音乐或搜索页收藏喜欢的曲目吧。")
        self.empty_hint.setObjectName("empty_hint")
        self.layout.addWidget(self.empty_hint)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("fancy_list")
        self.layout.addWidget(self.list_widget, 1)

        self.refresh_list()

    def _display_text(self, item_id: str) -> str:
        """本地曲目显示标题，其余显示原始条目 ID。"""
        if self.local_library_service is not None:
            track = self.local_library_service.get_by_id(item_id)
            if track is not None and track.title:
                return f"{track.title}  ({item_id})"
        return item_id

    def refresh_list(self) -> None:
        """从服务重新读取收藏并重建列表。"""
        self._favorites = self.favorite_service.list()
        self.list_widget.clear()
        for favorite in self._favorites:
            source = getattr(favorite.source, "value", favorite.source)
            self.list_widget.addItem(
                f"{self._display_text(favorite.item_id)}  [{source}]"
            )
        self.count_label.setText(f"共 {len(self._favorites)} 项收藏")
        self.empty_hint.setVisible(not self._favorites)

    def remove_selected(self) -> None:
        """移除当前选中项（用户触发，不涉及网络）。"""
        row = self.list_widget.currentRow()
        if row < 0 or row >= len(self._favorites):
            return
        self.favorite_service.remove(self._favorites[row].item_id)
        self.refresh_list()
