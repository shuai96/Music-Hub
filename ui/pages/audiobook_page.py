"""有声书页面：当前为占位状态，功能保持与阶段一致。"""

from ui.pages.base_page import BasePage


class AudiobookPage(BasePage):

    def __init__(self):
        super().__init__("有声书")
        self.init_ui()

    def init_ui(self):
        self.add_description(
            "管理有声书、章节、播放进度和阅读书签。"
        )

        self.add_section_title("我的书架")

        self.layout.addWidget(
            self.create_empty_state(
                "▤",
                "书架还是空的",
                "后续可以导入本地 MP3、M4B 等音频，到这里继续收听。",
            ),
            1,
        )
