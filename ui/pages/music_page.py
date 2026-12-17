"""本地音乐页面：导入本地音频、浏览标签信息并播放选中曲目。"""

from PySide6.QtWidgets import (
    QLabel,
    QHBoxLayout,
    QPushButton,
    QFileDialog,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
)

from ui.pages.base_page import BasePage
from ui.pages import to_playback_resource, local_track_to_audio_item
from core.services.local_library_service import LocalLibraryService, LocalTrack


def _format_duration(duration_ms: int) -> str:
    """把毫秒格式化为 ``mm:ss``，无时长时返回 ``--:--``。"""
    if not duration_ms or duration_ms <= 0:
        return "--:--"
    total = int(duration_ms) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


class MusicPage(BasePage):
    """展示并播放由 :class:`LocalLibraryService` 管理的本地音频。"""

    COLUMNS = ("歌曲名称", "艺术家", "专辑", "时长", "文件位置")

    def __init__(
        self,
        library_service: LocalLibraryService,
        player=None,
    ):
        super().__init__("音乐")

        self.library_service = library_service
        self.player = player
        self._tracks: list[LocalTrack] = []
        self.init_ui()
        self.refresh_table()

    def init_ui(self):
        self.add_description(
            "统一管理电脑中的本地音乐文件，导入后即可双击播放。"
        )

        # 导入 / 播放操作区域
        actions = QHBoxLayout()
        actions.setSpacing(10)

        import_folder_btn = QPushButton("⊞  导入文件夹")
        import_files_btn = QPushButton("♫  选择音频文件")
        self.play_btn = QPushButton("▶  播放选中")

        for button in (import_folder_btn, import_files_btn):
            button.setObjectName("toolbar_button")
        self.play_btn.setObjectName("primary_button")

        import_folder_btn.clicked.connect(self.import_folder)
        import_files_btn.clicked.connect(self.import_files)
        self.play_btn.clicked.connect(self.play_selected)

        actions.addWidget(import_folder_btn)
        actions.addWidget(import_files_btn)
        actions.addWidget(self.play_btn)
        actions.addStretch()

        self.layout.addLayout(actions)

        # 音乐数量
        self.count_label = QLabel("音乐库：0 首")
        self.count_label.setObjectName("section_title")

        self.layout.addWidget(self.count_label)

        # 音频列表：标题 / 艺术家 / 专辑 / 时长 / 路径
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setObjectName("music_table")
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)

        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self.play_row)

        self.layout.addWidget(self.table, 1)

        self.status_label = QLabel("请选择文件夹或音频文件导入。")
        self.status_label.setObjectName("description")

        self.layout.addWidget(self.status_label)

    def import_folder(self):
        directory = QFileDialog.getExistingDirectory(
            self,
            "选择音乐文件夹",
        )

        if not directory:
            return

        count = self.library_service.scan_directory(directory)
        self.refresh_table()
        self.status_label.setText(f"扫描完成，新增 {count} 首音频。")

    def import_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择音频文件",
            "",
            "音频文件 (*.mp3 *.flac *.wav *.m4a *.m4b "
            "*.aac *.ogg *.opus *.wma *.ape *.alac)"
        )

        if not files:
            return

        count = self.library_service.add_files(files)
        self.refresh_table()
        self.status_label.setText(f"导入完成，新增 {count} 首音频。")

    def refresh_table(self):
        self._tracks = self.library_service.get_tracks()
        self.table.setRowCount(len(self._tracks))

        for row, track in enumerate(self._tracks):
            values = (
                track.title,
                track.artist,
                track.album,
                _format_duration(track.duration_ms),
                track.path,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))

        self.count_label.setText(f"音乐库：{len(self._tracks)} 首")

    # ------------------------------------------------------------------
    # 播放
    # ------------------------------------------------------------------
    def play_row(self, index):
        """双击表格行时播放该行曲目。"""
        self.play_track_at(index.row())

    def play_selected(self):
        """点击“播放选中”时播放当前选中行。"""
        self.play_track_at(self.table.currentRow())

    def play_track_at(self, row: int):
        """把指定行的本地曲目转换为播放资源并交给播放器。"""
        if row < 0 or row >= len(self._tracks) or self.player is None:
            return
        item = local_track_to_audio_item(self._tracks[row])
        resource = to_playback_resource(item) if item is not None else None
        if resource is None:
            self.status_label.setText("该曲目无法播放。")
            return
        self.player.play_resource(resource)
        self.status_label.setText(f"正在播放：{resource.title}")
