"""
app/core/scheduler.py
APScheduler 定时任务管理

特性：
- 使用 AsyncIOScheduler
- 默认 Asia/Shanghai 时区
- 支持按 .env 配置的时间执行每日任务
- 周一到周五工作日执行
"""

from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.config import settings

logger = logging.getLogger(__name__)

scheduler: AsyncIOScheduler | None = None


async def _daily_job_wrapper():
    """定时任务入口：包装 daily_job_service 调用"""
    from app.services.daily_job_service import run_daily_job

    logger.info("⏰ 定时任务触发: daily_brief")
    try:
        result = await run_daily_job()
        logger.info(f"⏰ 定时任务完成: {result.get('status')}")
    except Exception as e:
        logger.error(f"⏰ 定时任务异常: {e}", exc_info=True)


def start_scheduler() -> None:
    """启动定时任务调度器"""
    global scheduler

    if scheduler is not None:
        logger.warning("Scheduler 已在运行")
        return

    # 解析配置的执行时间
    try:
        time_parts = settings.brief_schedule_time.split(":", maxsplit=1)
        hour, minute = int(time_parts[0]), int(time_parts[1])
    except (ValueError, AttributeError):
        hour, minute = 17, 0
        logger.warning(
            f"BRIEF_SCHEDULE_TIME 解析失败，使用默认值 {hour}:{minute:02d}"
        )

    scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")

    # 周一到周五，按配置时间执行
    scheduler.add_job(
        _daily_job_wrapper,
        trigger=CronTrigger(
            day_of_week="mon-fri",
            hour=hour,
            minute=minute,
            timezone="Asia/Shanghai",
        ),
        id="daily_brief",
        name="每日市场简报 + 个股分析",
        replace_existing=True,
    )

    scheduler.start()
    logger.info(
        f"✅ Scheduler 启动: 每周一至周五 {hour}:{minute:02d} (Asia/Shanghai) 执行"
    )

    # 打印下次执行时间
    job = scheduler.get_job("daily_brief")
    if job and job.next_run_time:
        logger.info(f"   下次执行: {job.next_run_time}")


def stop_scheduler() -> None:
    """停止定时任务调度器"""
    global scheduler

    if scheduler is None:
        return

    scheduler.shutdown(wait=False)
    scheduler = None
    logger.info("Scheduler 已停止")


def get_scheduler_status() -> dict:
    """获取调度器状态"""
    if scheduler is None:
        return {"running": False}

    jobs = []
    for job in scheduler.get_jobs():
        jobs.append({
            "id": job.id,
            "name": job.name,
            "next_run": str(job.next_run_time) if job.next_run_time else None,
        })

    return {
        "running": scheduler.running,
        "timezone": "Asia/Shanghai",
        "schedule_time": settings.brief_schedule_time,
        "jobs": jobs,
    }
