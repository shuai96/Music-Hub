# MusicHub

MusicHub 是一个面向 Ubuntu 的桌面端统一音频客户端，使用 PySide6 构建。目标是把在线音乐、有声书、播客与本地音频整合到同一个可长期使用的应用里。

## 当前状态

- 阶段：0 / 12（阶段 0「项目基础整理」进行中）。
- 已完成：主界面外壳（侧边栏、顶部搜索栏、页面容器、底部播放条）。
- 进行中：依赖、配置、日志、生命周期等基础设施整理；随后进入阶段 1 核心架构。

## 技术栈

| 类别 | 选型 |
| --- | --- |
| 界面 | PySide6 6.12.1 |
| 数据建模 / 持久化 | SQLAlchemy 2.1.10、Alembic 1.20.1 |
| 配置与校验 | Pydantic 2.14.4、pydantic-settings 2.16.4、python-dotenv 1.2.4 |
| 网络 | httpx 0.29.0 |
| 测试 | pytest 9.2.0 |
| 语言 / 平台 | Python 3.14.4，Ubuntu |

依赖的唯一事实源是 `requirements.txt`；`pyproject.toml` 只保存项目元数据与 pytest 配置，不重复声明依赖。

## 运行方式

```bash
cd /home/shuai/Projects/MusicHub
python3.14 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

## 数据目录

默认使用 XDG 风格目录，可通过配置项或 `MUSICHUB_` 前缀的环境变量（或项目根目录的 `.env`）覆盖：

- 数据目录：`~/.local/share/musichub`
  - 数据库：`~/.local/share/musichub/musichub.db`
  - 缓存：`~/.local/share/musichub/cache`
  - 封面：`~/.local/share/musichub/covers`
  - 下载：`~/.local/share/musichub/downloads`
  - 日志：`~/.local/share/musichub/logs/musichub.log`
- 配置目录：`~/.config/musichub`

首次启动会自动创建以上目录（`AppConfig.ensure_directories()`）。

## 阶段路线（规划概览）

目标是 Ubuntu 上可长期使用的统一音频客户端，规划分 12 个阶段推进（顺序与细节可能随实施调整）：

1. 阶段 0：项目基础整理（依赖、配置、日志、生命周期、文档）。
2. 阶段 1：核心架构（领域模型、仓储、服务层骨架）。
3. 阶段 2：数据持久化与迁移（SQLAlchemy / Alembic 基础设施）。
4. 阶段 3：本地音乐库扫描与入库。
5. 阶段 4：播放内核接入（mpv 绑定）。
6. 阶段 5：合规在线音源接入骨架。
7. 阶段 6：有声书模块。
8. 阶段 7：收藏、歌单与播放历史。
9. 阶段 8：本地标签读写（mutagen）。
10. 阶段 9：设置与首次启动引导。
11. 阶段 10：搜索与聚合体验。
12. 阶段 11–12：测试完善、打磨与发布准备。

## 法律与合规

- 仅通过合法、合规渠道访问在线音源；不破解、不绕过 DRM、不调用任何会员/付费专属播放接口。
- 受限平台采用「混合型 C」策略：合法音源在应用内播放，受限内容跳转到官方客户端，由官方客户端完成播放。
- 播客 RSS 暂缓（DEFERRED）：当前不引入 feedparser，也不实现任何播客订阅/抓取代码（界面上的播客入口仅为占位）。
