"""
app/api/routes_jobs.py
任务管理 API 路由
"""

from fastapi import APIRouter, BackgroundTasks

from app.core.scheduler import get_scheduler_status
from app.services.daily_job_service import run_daily_job

router = APIRouter(prefix="/api/jobs", tags=["任务"])


@router.post("/run-daily", summary="手动触发完整每日任务")
async def api_run_daily(background_tasks: BackgroundTasks):
    """
    手动触发完整 daily job（后台执行）

    包含：生成简报 → 个股分析 → Telegram 推送
    """
    background_tasks.add_task(run_daily_job)
    return {
        "status": "started",
        "message": "每日任务已在后台启动，完成后将推送到 Telegram",
    }


@router.post("/run-daily-sync", summary="同步执行每日任务（等待完成）")
async def api_run_daily_sync():
    """同步执行 daily job，等待完成后返回结果"""
    result = await run_daily_job()
    return result


@router.get("/scheduler", summary="查看定时任务状态")
async def api_scheduler_status():
    """获取当前 APScheduler 的状态和下次执行时间"""
    return get_scheduler_status()
