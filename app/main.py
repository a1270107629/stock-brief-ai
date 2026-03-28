"""
app/main.py
FastAPI 应用入口
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.core.config import settings, BASE_DIR
from app.db.session import init_db, close_db
from app.api.routes_web import router as web_router
from app.api.routes_briefs import router as briefs_router
from app.api.routes_stocks import router as stocks_router
from app.api.routes_jobs import router as jobs_router


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # ---- 启动 ----
    logger.info(f"🚀 {settings.app_name} 启动中...")
    await init_db()
    logger.info("✅ 数据库初始化完成")

    # 启动定时任务
    from app.core.scheduler import start_scheduler, stop_scheduler
    start_scheduler()

    yield

    # ---- 关闭 ----
    stop_scheduler()
    await close_db()
    logger.info(f"👋 {settings.app_name} 已关闭")


app = FastAPI(
    title=settings.app_name,
    description="A股 AI 市场简报",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.is_dev else None,
    redoc_url="/redoc" if settings.is_dev else None,
)

# ---- 挂载静态文件 ----
app.mount(
    "/static",
    StaticFiles(directory=str(BASE_DIR / "app" / "static")),
    name="static",
)

# ---- 注册路由 ----
app.include_router(web_router)
app.include_router(briefs_router)
app.include_router(stocks_router)
app.include_router(jobs_router)


# ---- 健康检查 ----
@app.get("/health", tags=["系统"])
async def health_check():
    from app.core.scheduler import get_scheduler_status

    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "scheduler": get_scheduler_status(),
    }
