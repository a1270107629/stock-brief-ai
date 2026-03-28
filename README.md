# StockBriefAI

A股 AI 市场简报 MVP —— 每天快速了解市场重点，自动分析自选股。

## 功能概览

- 📋 **每日市场简报**：自动抓取 A 股行情，AI 生成结构化简报
- ⭐ **自选股分析**：维护自选股列表，AI 逐只分析
- 📚 **历史记录**：按日期查看过往简报
- 📲 **Telegram 推送**：定时推送每日简报到 Telegram

## 技术栈

| 组件 | 技术 |
|------|------|
| 后端框架 | FastAPI |
| 模板引擎 | Jinja2 |
| 前端样式 | TailwindCSS (CDN) |
| 数据库 | SQLite + SQLAlchemy (async) |
| 行情数据 | AkShare |
| AI 分析 | OpenAI-compatible API |
| 定时任务 | APScheduler |
| 消息推送 | python-telegram-bot |

## 快速开始

### 1. 环境准备

```bash
# 克隆项目
git clone <repo-url>
cd stock-brief-ai

# 创建虚拟环境
python3.11 -m venv .venv
source .venv/bin/activate  # macOS/Linux
# .venv\Scripts\activate   # Windows

# 安装依赖
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env，填入你的 LLM API Key 和 Telegram Token
```

### 3. 启动应用

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 4. 访问

- 首页：http://localhost:8000
- API 文档：http://localhost:8000/docs
- 健康检查：http://localhost:8000/health

## 项目结构

```
stock-brief-ai/
├── app/
│   ├── main.py              # FastAPI 应用入口
│   ├── api/                  # 路由
│   │   ├── routes_web.py     # 页面路由
│   │   ├── routes_briefs.py  # 简报 API
│   │   └── routes_stocks.py  # 自选股 API
│   ├── core/
│   │   └── config.py         # 应用配置
│   ├── db/
│   │   ├── session.py        # 数据库会话
│   │   └── models.py         # 数据模型
│   ├── services/             # 业务逻辑（TODO）
│   ├── collectors/           # 数据采集（TODO）
│   ├── prompts/              # Prompt 模板（TODO）
│   ├── templates/            # Jinja2 页面模板
│   ├── static/               # 静态资源
│   └── utils/                # 工具函数
├── scripts/                  # 运维脚本
├── tests/                    # 测试
├── data/                     # 数据文件（SQLite 等）
├── requirements.txt
├── .env.example
└── README.md
```

## 开发进度

- [x] 阶段一：项目骨架搭建
- [ ] 阶段二：AkShare 数据采集
- [ ] 阶段三：LLM 简报生成
- [ ] 阶段四：自选股 CRUD + 个股分析
- [ ] 阶段五：定时任务 + Telegram 推送
- [ ] 阶段六：UI 完善 + 上线

## 免责声明

本项目生成的简报和分析仅供学习参考，不构成任何投资建议。
