"""音乐榜单页：跨平台展示热门曲目，仅对可播放条目提供播放按钮。

法律边界：只有 ``can_play()`` 为真的条目才出现“▶ 播放”按钮，且播放一律
通过 :func:`to_playback_resource` 转换后交给 :class:`PlayerManager`。本页
不绑定任何具体音源，只要提供方暴露可调用的 ``get_charts`` 即可接入。
"""

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt

from core.domain.models.audio_item import AudioItem
from ui.pages.base_page import BasePage
from ui.pages import to_playback_resource


def _clear_layout(layout) -> None:
    """移除布局中的全部控件并删除，供刷新榜单时复用。"""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class ChartsPage(BasePage):
    """展示热门曲目榜单，并按能力严格门控播放操作。"""

    def __init__(self, providers: dict, player, limit: int = 20):
        super().__init__("音乐榜单")

        self.providers = providers or {}
        self.player = player
        self.limit = limit

        # 供测试与 UI 查询的公开状态
        self.rows: list[dict] = []
        self.chart_items: dict[str, AudioItem] = {}
        self.play_buttons: dict[str, QPushButton] = {}

        self.init_ui()
        self.refresh()

    def init_ui(self):
        """构建工具栏、状态标签与可滚动的榜单容器。"""
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        self.refresh_btn = QPushButton("↻  刷新")
        self.refresh_btn.setObjectName("toolbar_button")
        self.refresh_btn.clicked.connect(self.refresh)

        self.status_label = QLabel("正在加载榜单...")
        self.status_label.setObjectName("description")
        self.status_label.setWordWrap(True)

        toolbar.addWidget(self.refresh_btn)
        toolbar.addWidget(self.status_label, 1)
        self.layout.addLayout(toolbar)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setObjectName("results_scroll")
        self.results_widget = QWidget()
        self.results_widget.setObjectName("results_widget")
        self.results_layout = QVBoxLayout(self.results_widget)
        self.results_layout.setContentsMargins(2, 2, 8, 2)
        self.results_layout.setSpacing(10)
        self.scroll_area.setWidget(self.results_widget)
        self.layout.addWidget(self.scroll_area, 1)

    # ------------------------------------------------------------------
    # 榜单加载与渲染
    # ------------------------------------------------------------------
    def _find_charts_provider(self):
        """从提供方中找出第一个暴露可调用 ``get_charts`` 的实例。"""
        for provider in self.providers.values():
            getter = getattr(provider, "get_charts", None)
            if callable(getter):
                return provider
        return None

    def refresh(self) -> None:
        """重新拉取榜单并重建列表；无提供方/空结果/异常均安全处理。"""
        self._clear_rows()

        provider = self._find_charts_provider()
        if provider is None:
            self.status_label.setText("暂无榜单提供方。")
            self.results_layout.addWidget(
                self.create_empty_state("♫", "暂无榜单", "当前没有可用的榜单来源。")
            )
            return

        try:
            items = provider.get_charts(self.limit) or []
        except Exception as exc:  # 榜单服务异常不应让界面崩溃
            self.status_label.setText(f"榜单加载失败: {exc}")
            self.results_layout.addWidget(
                self.create_empty_state("!", "榜单加载失败", str(exc))
            )
            return

        if not items:
            self.status_label.setText("榜单暂无数据。")
            self.results_layout.addWidget(
                self.create_empty_state("♫", "暂无榜单数据", "稍后再试吧。")
            )
            return

        self.status_label.setText(f"已加载 {len(items)} 首热门曲目。")
        for rank, item in enumerate(items, start=1):
            self._add_chart_row(rank, item)
        self.results_layout.addStretch()

    def _clear_rows(self) -> None:
        """清空上一轮榜单及按钮映射。"""
        _clear_layout(self.results_layout)
        self.rows.clear()
        self.chart_items.clear()
        self.play_buttons.clear()

    def _add_chart_row(self, rank: int, item: AudioItem) -> None:
        """构造单行榜单：名次、封面占位、标题、歌手与（可选）播放按钮。"""
        row_widget = QFrame()
        row_widget.setObjectName("result_row")
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(14, 12, 14, 12)
        row_layout.setSpacing(12)

        rank_label = QLabel(f"{rank:02d}")
        rank_label.setObjectName("section_title")
        rank_label.setFixedWidth(28)
        rank_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row_layout.addWidget(rank_label)

        # 封面占位，保持与搜索页一致的风格
        cover = QLabel("♫")
        cover.setObjectName("card_icon")
        cover.setFixedWidth(30)
        row_layout.addWidget(cover)

        info = QVBoxLayout()
        info.setSpacing(4)

        title = QLabel(item.title or item.id)
        title.setObjectName("card_title")

        meta = QLabel(item.artist or "未知歌手")
        meta.setObjectName("description")

        info.addWidget(title)
        info.addWidget(meta)
        row_layout.addLayout(info, 1)

        play_button = None
        if item.can_play():
            play_button = QPushButton("▶  播放")
            play_button.setObjectName("primary_button")
            play_button.clicked.connect(lambda checked=False, i=item: self.play_item(i))
            row_layout.addWidget(play_button)
            self.play_buttons[item.id] = play_button

        self.chart_items[item.id] = item
        self.rows.append(
            {
                "rank": rank,
                "item": item,
                "widget": row_widget,
                "play_button": play_button,
            }
        )
        self.results_layout.addWidget(row_widget)

    # ------------------------------------------------------------------
    # 用户触发的操作
    # ------------------------------------------------------------------
    def play_item(self, item: AudioItem) -> bool:
        """仅播放可播放条目，交由 :class:`PlayerManager` 处理。"""
        resource = to_playback_resource(item)
        if resource is None or self.player is None:
            self.status_label.setText("该条目不可直接播放。")
            return False
        self.player.play_resource(resource)
        self.status_label.setText(f"正在播放：{resource.title}")
        return True
