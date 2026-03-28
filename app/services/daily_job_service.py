"""
app/services/daily_job_service.py
每日任务编排服务

完整 daily job 流程：
1. 记录任务开始 (job_runs)
2. 生成市场简报
3. 获取自选股列表
4. 批量生成个股分析
5. 拼装推送摘要
6. 发送 Telegram 推送
7. 记录任务完成
"""

from __future__ import annotations

import json
import logging
from datetime import date

from app.db.session import async_session_factory
from app.services.brief_service import generate_daily_brief
from app.services.job_service import start_job, finish_job
from app.services.push_service import (
    send_telegram,
    format_unified_brief,
)
from app.services.stock_analysis_service import analyze_watchlist
from app.services.watchlist_service import get_active_codes

logger = logging.getLogger(__name__)


def _log_event(event: str, **fields) -> None:
    logger.info(json.dumps({"event": event, **fields}, ensure_ascii=False, default=str))


async def run_daily_job() -> dict:
    """
    执行完整每日任务

    Returns:
        {"status": str, "brief": ..., "analyses": ..., "push": ...}
    """
    target_date = date.today()
    date_str = target_date.isoformat()
    job_id = await start_job("daily_brief")

    errors = []
    failed_steps = []
    result_summary = {
        "date": date_str,
        "status": "success",
        "brief_ok": False,
        "stocks_total": 0,
        "stocks_success": 0,
        "push_ok": False,
        "steps": {
            "brief": {"status": "pending", "error": ""},
            "stocks": {"status": "pending", "error": ""},
            "push": {"status": "pending", "error": ""},
        },
        "stocks": [],
    }

    # ---- Step 1: 生成市场简报 ----
    logger.info(f"[DailyJob] Step 1: 生成市场简报 ({date_str})")
    _log_event("daily_job_step_started", job_id=job_id, step="brief", date=date_str)
    brief_result = await generate_daily_brief(target_date)

    if brief_result.success:
        result_summary["brief_ok"] = True
        result_summary["steps"]["brief"]["status"] = (
            "partial_success" if brief_result.fallback_used or brief_result.error else "success"
        )
        if brief_result.error:
            result_summary["steps"]["brief"]["error"] = brief_result.error
            errors.append(f"简报降级: {brief_result.error}")
        logger.info("[DailyJob] 简报生成成功")
        _log_event(
            "daily_job_step_completed",
            job_id=job_id,
            step="brief",
            status=result_summary["steps"]["brief"]["status"],
            fallback_used=brief_result.fallback_used,
            warning=brief_result.error,
        )
    else:
        result_summary["steps"]["brief"]["status"] = "failed"
        result_summary["steps"]["brief"]["error"] = brief_result.error or ""
        errors.append(f"简报失败: {brief_result.error}")
        failed_steps.append("brief")
        logger.error(f"[DailyJob] 简报生成失败: {brief_result.error}")
        _log_event(
            "daily_job_step_completed",
            job_id=job_id,
            step="brief",
            status="failed",
            error=brief_result.error,
        )

    # ---- Step 2: 获取自选股并分析（携带市场上下文） ----
    logger.info("[DailyJob] Step 2: 自选股分析")
    result_summary["steps"]["stocks"]["status"] = "success"
    _log_event("daily_job_step_started", job_id=job_id, step="stocks", date=date_str)
    stock_results = []

    # 提取市场上下文供个股分析使用
    market_context = ""
    if brief_result.success and brief_result.brief:
        b = brief_result.brief
        market_context = f"今日市场主线: {b.headline}。{b.main_line}"

    try:
        async with async_session_factory() as db:
            codes = await get_active_codes(db)

        if codes:
            stock_results = await analyze_watchlist(
                codes, target_date, market_context=market_context,
            )
            success_count = sum(1 for r in stock_results if r.success)
            degraded_count = sum(1 for r in stock_results if r.success and r.error)
            result_summary["stocks_total"] = len(stock_results)
            result_summary["stocks_success"] = success_count
            result_summary["stocks"] = [
                {
                    "stock_code": r.stock_code,
                    "stock_name": r.stock_name,
                    "success": r.success,
                    "stance": r.analysis.stance if r.analysis else "",
                    "error": r.error or "",
                }
                for r in stock_results
            ]

            if success_count < len(stock_results):
                failed_codes = [r.stock_code for r in stock_results if not r.success]
                errors.append(f"个股分析部分失败: {','.join(failed_codes)}")
                failed_steps.append("stocks")
                result_summary["steps"]["stocks"]["status"] = "partial_success"
                result_summary["steps"]["stocks"]["error"] = f"失败股票: {','.join(failed_codes)}"

            if degraded_count:
                degraded_codes = [r.stock_code for r in stock_results if r.success and r.error]
                errors.append(f"个股分析降级: {','.join(degraded_codes)}")
                result_summary["steps"]["stocks"]["status"] = "partial_success"
                result_summary["steps"]["stocks"]["error"] = (
                    result_summary["steps"]["stocks"]["error"]
                    or f"降级股票: {','.join(degraded_codes)}"
                )

            logger.info(f"[DailyJob] 个股分析: {success_count}/{len(stock_results)} 成功")
            _log_event(
                "daily_job_step_completed",
                job_id=job_id,
                step="stocks",
                status=result_summary["steps"]["stocks"]["status"],
                success_count=success_count,
                total=len(stock_results),
                degraded_count=degraded_count,
            )
        else:
            logger.info("[DailyJob] 无自选股，跳过个股分析")
            result_summary["steps"]["stocks"]["status"] = "success"
            _log_event(
                "daily_job_step_completed",
                job_id=job_id,
                step="stocks",
                status="success",
                total=0,
            )
    except Exception as e:
        errors.append(f"个股分析异常: {str(e)}")
        failed_steps.append("stocks")
        result_summary["steps"]["stocks"]["status"] = "failed"
        result_summary["steps"]["stocks"]["error"] = str(e)
        logger.error(f"[DailyJob] 个股分析异常: {e}", exc_info=True)
        _log_event(
            "daily_job_step_completed",
            job_id=job_id,
            step="stocks",
            status="failed",
            error=str(e),
        )

    # ---- Step 3: Telegram 推送（统一摘要版） ----
    logger.info("[DailyJob] Step 3: Telegram 推送")
    _log_event("daily_job_step_started", job_id=job_id, step="push", date=date_str)
    try:
        push_text = format_unified_brief(brief_result, stock_results, date_str)
        if push_text:
            result_summary["push_ok"] = await send_telegram(push_text)
            result_summary["steps"]["push"]["status"] = (
                "success" if result_summary["push_ok"] else "failed"
            )
            if not result_summary["push_ok"]:
                failed_steps.append("push")
                result_summary["steps"]["push"]["error"] = "Telegram 发送失败或未配置"
                errors.append("推送失败: Telegram 发送失败或未配置")
        else:
            logger.info("[DailyJob] 无内容可推送")
            result_summary["steps"]["push"]["status"] = "failed"
            result_summary["steps"]["push"]["error"] = "无可推送内容"
            failed_steps.append("push")
            errors.append("推送失败: 无可推送内容")

        _log_event(
            "daily_job_step_completed",
            job_id=job_id,
            step="push",
            status=result_summary["steps"]["push"]["status"],
            push_ok=result_summary["push_ok"],
        )

    except Exception as e:
        logger.error(f"[DailyJob] 推送异常: {e}")
        failed_steps.append("push")
        result_summary["steps"]["push"]["status"] = "failed"
        result_summary["steps"]["push"]["error"] = str(e)
        errors.append(f"推送异常: {str(e)}")
        _log_event(
            "daily_job_step_completed",
            job_id=job_id,
            step="push",
            status="failed",
            error=str(e),
        )
        # 推送失败不影响整体状态

    # ---- 确定最终状态 ----
    if not errors:
        final_status = "success"
    elif result_summary["brief_ok"]:
        final_status = "partial_success"
    else:
        final_status = "failed"

    result_summary["status"] = final_status
    result_summary["failed_steps"] = failed_steps
    result_summary["error_summary"] = "；".join(errors) if errors else ""

    await finish_job(
        job_id=job_id,
        status=final_status,
        detail=json.dumps(result_summary, ensure_ascii=False),
        error_message="; ".join(errors) if errors else "",
    )

    logger.info(f"[DailyJob] 完成: {final_status}")
    _log_event(
        "daily_job_completed",
        job_id=job_id,
        date=date_str,
        status=final_status,
        failed_steps=failed_steps,
    )
    return result_summary
