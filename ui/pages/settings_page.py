"""设置页面：展示数据目录与合规说明（MVP 阶段功能开关暂不开放）。"""

from PySide6.QtWidgets import QLabel, QVBoxLayout, QHBoxLayout, QFrame

from app.config import AppConfig
from ui.pages.base_page import BasePage


class SettingsPage(BasePage):
    """只读呈现关键路径与应用说明，保持真实内容而非占位标签。"""

    def __init__(self, config: AppConfig):
        super().__init__("设置")
        self.config = config

        self.add_description("MusicHub 设置与运行信息。")

        # ---- 应用信息卡片 ----
        info_card = QFrame()
        info_card.setObjectName("settings_card")
        info_layout = QVBoxLayout(info_card)
        info_layout.setContentsMargins(20, 18, 20, 18)
        info_layout.setSpacing(10)

        for label, value in (
            ("应用名称", config.app_name),
            ("数据目录", str(config.data_dir)),
            ("配置目录", str(config.config_dir)),
            ("数据库文件", str(config.database_path)),
            ("日志级别", config.log_level),
        ):
            row = QHBoxLayout()
            row.setSpacing(12)
            key = QLabel(label)
            key.setObjectName("description")
            key.setFixedWidth(88)
            val = QLabel(str(value))
            val.setObjectName("card_title")
            val.setWordWrap(True)
            row.addWidget(key)
            row.addWidget(val, 1)
            info_layout.addLayout(row)

        self.layout.addWidget(info_card)

        # ---- 合规说明卡片 ----
        note_card = QFrame()
        note_card.setObjectName("settings_card")
        note_layout = QVBoxLayout(note_card)
        note_layout.setContentsMargins(20, 18, 20, 18)
        note_layout.setSpacing(8)

        note_title = QLabel("合规说明")
        note_title.setObjectName("section_title")
        note_layout.addWidget(note_title)

        for text in (
            "在线音乐仅提供官方页面跳转，不在应用内播放受限平台的音频；"
            "不破解、不绕过 DRM、不调用会员或付费专属播放接口。",
            "播放、音量、收藏、历史与本地音乐导入等功能均已启用；"
            "功能性偏好开关将在后续版本提供。",
        ):
            label = QLabel(text)
            label.setObjectName("description")
            label.setWordWrap(True)
            note_layout.addWidget(label)

        self.layout.addWidget(note_card)
        self.add_stretch()
