"""搜索结果页：跨来源展示结果，并按能力严格区分“可播放”与“仅跳转”。

法律边界：只有 ``can_play()`` 为真的条目才出现“播放”按钮；只有
``needs_official_link()`` 为真的条目才出现“在官方平台打开”按钮，且跳转
一律通过对应提供方的 ``open_official`` 完成。本页不提供任何其它播放路径。
"""

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QCloseEvent

from app.logging_config import get_logger
from core.domain.enums import Capability, SourceType
from core.domain.models.audio_item import AudioItem
from core.services.search_service import SearchService
from ui.pages.base_page import BasePage
from ui.pages import to_playback_resource

logger = get_logger("ui.search_page")


def _format_duration(duration_ms: int) -> str:
    """把毫秒格式化为 ``mm:ss``。"""
    if not duration_ms or duration_ms <= 0:
        return "--:--"
    total = int(duration_ms) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


def _clear_layout(layout) -> None:
    """移除布局中的全部控件并删除，供刷新结果时复用。"""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class _SearchWorker(QObject):
    """在后台线程执行检索，用信号把分组结果或错误送回 GUI 线程。

    仅持有搜索服务的一个可调用引用，不接触任何 Qt 控件；搜索服务本身
    保持框架无关，Qt 只存在于本 UI 模块。
    """

    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, callable_, keyword: str, limit: int):
        super().__init__()
        self._callable = callable_
        self._keyword = keyword
        self._limit = limit

    @Slot()
    def run(self) -> None:
        try:
            grouped = self._callable(self._keyword, self._limit)
        except Exception as exc:
            logger.exception("搜索失败 (async): keyword=%r", self._keyword)
            self.error.emit(str(exc))
            return
        self.finished.emit(grouped)


class SearchPage(BasePage):
    """按来源分组展示搜索结果并提供受能力约束的操作。"""

    def __init__(
        self,
        search_service: SearchService,
        player=None,
        providers: dict[SourceType, object] | None = None,
    ):
        super().__init__("搜索结果")

        self.search_service = search_service
        self.player = player
        self.providers = (
            providers
            if providers is not None
            else {
                provider.provider_id: provider
                for provider in search_service.registry.all()
            }
        )

        # 供测试与 UI 查询的公开状态
        self.rows: list[dict] = []
        self.result_items: dict[str, AudioItem] = {}
        self.play_buttons: dict[str, QPushButton] = {}
        self.official_buttons: dict[str, QPushButton] = {}
        self.badges: dict[str, str] = {}

        # 异步搜索状态：后台线程/worker 的引用与运行标志。
        self._search_running = False
        self._search_thread: QThread | None = None
        self._search_worker: _SearchWorker | None = None

        self.init_ui()

    def init_ui(self):
        # 搜索栏：图标 + 输入 + 搜索按钮
        search_bar = QHBoxLayout()
        search_bar.setSpacing(10)

        search_box = QFrame()
        search_box.setObjectName("search_box")
        search_box_layout = QHBoxLayout(search_box)
        search_box_layout.setContentsMargins(12, 0, 12, 0)
        search_box_layout.setSpacing(8)

        search_icon = QLabel("⌕")
        search_icon.setObjectName("search_icon")

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("输入关键词搜索音乐...")
        self.search_input.setObjectName("header_search")

        search_box_layout.addWidget(search_icon)
        search_box_layout.addWidget(self.search_input)

        self.search_button = QPushButton("搜索")
        self.search_button.setObjectName("primary_button")
        self.search_input.returnPressed.connect(self.perform_search_from_input)
        self.search_button.clicked.connect(self.perform_search_from_input)

        search_bar.addWidget(search_box, 1)
        search_bar.addWidget(self.search_button)
        self.layout.addLayout(search_bar)

        self.status_label = QLabel("输入关键词开始搜索。")
        self.status_label.setObjectName("description")
        self.layout.addWidget(self.status_label)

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
    # 搜索与渲染
    # ------------------------------------------------------------------
    def perform_search_from_input(self) -> None:
        """响应搜索框回车或按钮点击：走异步入口，避免阻塞 GUI 线程。"""
        self.request_search(self.search_input.text())

    def perform_search(self, keyword: str, limit: int = 20) -> None:
        """同步调用搜索服务并重建结果列表；供测试与程序化调用使用。

        保持同步语义（就地完成检索并渲染），确保既有调用方在返回后即可
        立即读取渲染结果。真正的 GUI 触发走 :meth:`request_search`，不在
        GUI 线程执行这里的同步检索。
        """
        self.clear_results()

        keyword = (keyword or "").strip()
        if not keyword:
            self.status_label.setText("请输入关键词。")
            return

        self.status_label.setText("搜索中...")
        logger.info("搜索开始 (sync): keyword=%r, limit=%d", keyword, limit)
        try:
            grouped = self.search_service.search_grouped_sorted(keyword, limit)
        except Exception as exc:  # 单个提供方失败不应让界面崩溃
            logger.exception("搜索失败 (sync): keyword=%r", keyword)
            self.status_label.setText(f"搜索失败: {exc}")
            return

        self._render_results(grouped)

    def request_search(self, keyword: str, limit: int = 20) -> None:
        """UI 专用入口：在后台线程检索，完成后再回到 GUI 线程渲染。

        立即返回，不阻塞 GUI；同一时刻只允许一个搜索在运行。搜索按钮在
        检索期间禁用，避免出现重复或乱序的结果覆盖。
        """
        keyword = (keyword or "").strip()
        if not keyword:
            self.status_label.setText("请输入关键词。")
            self.search_button.setEnabled(True)
            return
        if self._search_running:
            # 已有搜索在执行，忽略本次请求，按钮保持禁用。
            return

        self._search_running = True
        self.search_button.setEnabled(False)
        self.status_label.setText("搜索中…")
        self.clear_results()
        logger.info("搜索开始 (async): keyword=%r, limit=%d", keyword, limit)

        thread = QThread(self)
        worker = _SearchWorker(
            self.search_service.search_grouped_sorted, keyword, limit
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_search_finished)
        worker.error.connect(self._on_search_error)

        # 保持引用，避免线程对象与 worker 被垃圾回收。
        self._search_thread = thread
        self._search_worker = worker
        thread.start()

    def _on_search_finished(self, grouped: dict) -> None:
        """后台检索成功：在 GUI 线程渲染结果并复位按钮。"""
        self._search_running = False
        self.search_button.setEnabled(True)
        try:
            self._render_results(grouped)
        finally:
            self._cleanup_search_thread()

    def _on_search_error(self, msg: str) -> None:
        """后台检索失败：显示错误并恢复可用状态。"""
        self._search_running = False
        self.search_button.setEnabled(True)
        self.status_label.setText(f"搜索失败: {msg}")
        self._cleanup_search_thread()

    def _cleanup_search_thread(self) -> None:
        """退出并回收后台线程/worker，可被重复调用而不出错。"""
        thread = self._search_thread
        worker = self._search_worker
        self._search_thread = None
        self._search_worker = None

        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            if thread.isRunning():
                thread.quit()
                thread.wait()
            thread.deleteLater()

    def closeEvent(self, event: QCloseEvent) -> None:
        """页面/窗口关闭时先停掉后台检索，避免野线程。"""
        self._cleanup_search_thread()
        super().closeEvent(event)

    def _render_results(self, grouped: dict) -> None:
        """把分组结果渲染成来源标题 + 结果行（同步/异步共用）。"""
        groups = [
            (source, items)
            for source, items in grouped.items()
            if items
        ]
        total = sum(len(items) for _, items in groups)
        playable = sum(
            1 for _, items in groups for item in items if item.can_play()
        )
        logger.info(
            "搜索完成: 共 %d 条结果，可播放 %d 条，来自 %d 个来源",
            total,
            playable,
            len(groups),
        )
        if not groups:
            self.status_label.setText("没有找到相关内容。")
            return

        self.status_label.setText(
            f"找到 {total} 条结果，来自 {len(groups)} 个来源。"
        )

        for source, items in groups:
            # 跨线程 Signal(dict) 会把 str 枚举键转成普通 str，这里还原类型，
            # 保证来源标题仍能取到提供方展示名（同步路径已经是 SourceType）。
            if not isinstance(source, SourceType):
                source = SourceType(source)
            self.results_layout.addWidget(self._source_header(source))
            for item in items:
                self._add_result_row(item)
        self.results_layout.addStretch()

    def clear_results(self) -> None:
        """清空上一轮结果及按钮映射。"""
        _clear_layout(self.results_layout)
        self.rows.clear()
        self.result_items.clear()
        self.play_buttons.clear()
        self.official_buttons.clear()
        self.badges.clear()

    def _source_header(self, source: SourceType) -> QLabel:
        """来源分组标题，优先使用提供方展示名。"""
        provider = self.providers.get(source)
        name = getattr(provider, "display_name", None) or source.value
        label = QLabel(f"◆  {name}")
        label.setObjectName("section_title")
        return label

    def _badge_for(self, item: AudioItem) -> str:
        """根据条目能力返回徽章文案。"""
        if Capability.GET_PLAYLIST in item.capabilities:
            return "歌单"
        if item.can_play():
            return "可播放"
        if item.needs_official_link():
            return "仅跳转"
        return "仅展示"

    @staticmethod
    def _badge_object_name(badge_text: str) -> str:
        """把徽章文案映射到 QSS 可识别的 objectName。"""
        return {
            "可播放": "badge_playable",
            "仅跳转": "badge_link",
            "歌单": "badge_playlist",
        }.get(badge_text, "badge_info")

    def _add_result_row(self, item: AudioItem) -> None:
        """构造单条结果；按能力决定是否放置操作按钮。"""
        row_widget = QFrame()
        row_widget.setObjectName("result_row")
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(14, 12, 14, 12)
        row_layout.setSpacing(12)

        # 左侧图标占位
        icon = QLabel("♫")
        icon.setObjectName("card_icon")
        icon.setFixedWidth(30)
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        row_layout.addWidget(icon)

        info = QVBoxLayout()
        info.setSpacing(4)

        title = QLabel(item.title or item.id)
        title.setObjectName("card_title")

        meta = QLabel(
            " · ".join(
                part
                for part in (
                    item.artist,
                    item.album,
                    _format_duration(item.duration_ms),
                )
                if part
            ) or "暂无更多信息"
        )
        meta.setObjectName("description")

        badge_text = self._badge_for(item)
        badge = QLabel(badge_text)
        badge.setObjectName(self._badge_object_name(badge_text))

        info.addWidget(title)
        info.addWidget(meta)
        info.addWidget(badge, alignment=Qt.AlignmentFlag.AlignLeft)
        row_layout.addLayout(info, 1)

        play_button = None
        official_button = None
        if item.can_play():
            play_button = QPushButton("▶  播放")
            play_button.setObjectName("primary_button")
            play_button.clicked.connect(lambda checked=False, i=item: self.play_item(i))
            row_layout.addWidget(play_button)
            self.play_buttons[item.id] = play_button
        elif item.needs_official_link():
            official_button = QPushButton("↗  在官方平台打开")
            official_button.setObjectName("toolbar_button")
            official_button.clicked.connect(
                lambda checked=False, i=item: self.open_official(i)
            )
            row_layout.addWidget(official_button)
            self.official_buttons[item.id] = official_button

        self.result_items[item.id] = item
        self.badges[item.id] = badge_text
        self.rows.append(
            {
                "item": item,
                "badge": badge_text,
                "widget": row_widget,
                "play_button": play_button,
                "official_button": official_button,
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

    def open_official(self, item: AudioItem) -> bool:
        """通过对应提供方打开官方页面；仅用于需要跳转的条目。"""
        if not item.needs_official_link() or not item.official_url:
            return False
        provider = self.providers.get(item.source)
        opener = getattr(provider, "open_official", None)
        if not callable(opener):
            return False
        opener(item.official_url)
        return True
