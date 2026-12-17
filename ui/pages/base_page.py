"""页面基类：统一页边距，并提供标题/空状态等复用组件，减少各页面重复代码。"""

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QFrame,
)
from PySide6.QtCore import Qt


class BasePage(QWidget):
    """所有内容页的共同基类；保留 ``self.layout`` 供子类直接使用。"""

    def __init__(self, title: str):
        super().__init__()

        self.title = title

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(36, 30, 36, 28)
        self.layout.setSpacing(16)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("page_title")

        self.layout.addWidget(self.title_label)

    def add_description(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("description")
        label.setWordWrap(True)
        self.layout.addWidget(label)
        return label

    def add_section_title(self, text: str) -> QLabel:
        """添加分组小标题，供各页面统一调用。"""
        label = QLabel(text)
        label.setObjectName("section_title")
        self.layout.addWidget(label)
        return label

    def create_empty_state(
        self, icon: str, title: str, subtitle: str = ""
    ) -> QFrame:
        """构造一个居中的空状态卡片。"""
        card = QFrame()
        card.setObjectName("empty_state")

        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 32, 24, 32)
        layout.setSpacing(8)

        icon_label = QLabel(icon)
        icon_label.setObjectName("empty_icon")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title_label = QLabel(title)
        title_label.setObjectName("empty_title")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(icon_label)
        layout.addWidget(title_label)

        if subtitle:
            sub_label = QLabel(subtitle)
            sub_label.setObjectName("empty_subtitle")
            sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sub_label.setWordWrap(True)
            layout.addWidget(sub_label)

        return card

    @staticmethod
    def make_row(*widgets, stretch=None) -> QHBoxLayout:
        """快速构造一条水平布局。"""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        for widget in widgets:
            row.addWidget(widget)
        if stretch is not None:
            row.addStretch(stretch)
        return row

    def add_stretch(self):
        self.layout.addStretch()
