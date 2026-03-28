"""
app/services/job_service.py
任务运行记录服务

记录 daily job 的开始、成功、部分成功、失败、耗时
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.db.models import JobRun
from app.db.session import async_session_factory

logger = logging.getLogger(__name__)


async def start_job(job_name: str) -> int:
    """
    记录任务开始

    Returns:
        job_run id
    """
    async with async_session_factory() as session:
        job = JobRun(
            job_name=job_name,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        session.add(job)
        await session.commit()
        await session.refresh(job)
        logger.info(f"Job started: {job_name} (id={job.id})")
        return job.id


async def finish_job(
    job_id: int,
    status: str,
    detail: str = "",
    error_message: str = "",
) -> None:
    """
    记录任务完成

    Args:
        job_id: start_job 返回的 id
        status: "success" / "partial_success" / "failed"
        detail: 运行详情
        error_message: 错误摘要
    """
    from sqlalchemy import select

    async with async_session_factory() as session:
        stmt = select(JobRun).where(JobRun.id == job_id)
        result = await session.execute(stmt)
        job = result.scalar_one_or_none()

        if not job:
            logger.error(f"Job id={job_id} not found")
            return

        now = datetime.now(timezone.utc)
        job.status = status
        job.finished_at = now
        if job.started_at:
            started = job.started_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            job.duration_seconds = (now - started).total_seconds()
        job.detail = detail[:8000] if detail else None
        job.error_message = error_message[:2000] if error_message else None

        await session.commit()
        logger.info(
            f"Job finished: {job.job_name} (id={job_id}) "
            f"status={status} duration={job.duration_seconds:.1f}s"
        )
