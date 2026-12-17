"""播放历史页面：列出最近的播放记录并支持清空。"""

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
)

from core.services.history_service import HistoryService
from core.services.local_library_service import LocalLibraryService
from ui.pages.base_page import BasePage


def _format_position(position_ms: int) -> str:
    """把播放位置格式化为 ``mm:ss``。"""
    total = max(0, int(position_ms or 0)) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


class HistoryPage(BasePage):
    """展示 :class:`HistoryService` 中的最近播放记录。"""

    def __init__(
        self,
        history_service: HistoryService,
        local_library_service: LocalLibraryService | None = None,
    ):
        super().__init__("播放历史")
        self.history_service = history_service
        self.local_library_service = local_library_service
        self._records = []

        self.add_description("最近听过的内容会按时间倒序显示在这里。")

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.refresh_btn = QPushButton("↻  刷新")
        self.clear_btn = QPushButton("✕  清空历史")

        self.refresh_btn.setObjectName("toolbar_button")
        self.clear_btn.setObjectName("toolbar_button")

        self.refresh_btn.clicked.connect(self.refresh_list)
        self.clear_btn.clicked.connect(self.clear_history)
        actions.addWidget(self.refresh_btn)
        actions.addWidget(self.clear_btn)
        actions.addStretch()
        self.layout.addLayout(actions)

        self.count_label = QLabel("共 0 条记录")
        self.count_label.setObjectName("section_title")
        self.layout.addWidget(self.count_label)

        self.empty_hint = QLabel("还没有播放记录，听一首歌后就会显示在这里。")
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
        """从服务重新读取最近播放记录。"""
        self._records = self.history_service.get_recent()
        self.list_widget.clear()
        for record in self._records:
            source = getattr(record.source, "value", record.source)
            self.list_widget.addItem(
                f"{self._display_text(record.item_id)}  "
                f"[{source}]  {_format_position(record.position_ms)}"
            )
        self.count_label.setText(f"共 {len(self._records)} 条记录")
        self.empty_hint.setVisible(not self._records)

    def clear_history(self) -> None:
        """清空全部播放历史（用户触发）。"""
        self.history_service.clear()
        self.refresh_list()
