"""播客页面：当前为占位状态，功能保持与阶段一致。"""

from ui.pages.base_page import BasePage


class PodcastPage(BasePage):

    def __init__(self):
        super().__init__("播客")
        self.init_ui()

    def init_ui(self):
        self.add_description(
            "管理播客订阅、节目和单集播放记录。"
        )

        self.add_section_title("我的订阅")

        self.layout.addWidget(
            self.create_empty_state(
                "◉",
                "还没有订阅",
                "后续将支持 RSS 播客订阅，订阅后节目会显示在这里。",
            ),
            1,
        )
