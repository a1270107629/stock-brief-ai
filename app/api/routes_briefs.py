"""
app/api/routes_briefs.py
市场简报 API 路由
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.services.brief_service import (
    generate_daily_brief,
    get_brief_by_date,
    get_brief_list,
)

router = APIRouter(prefix="/api/briefs", tags=["市场简报"])


@router.get("/today", summary="获取今日简报")
async def get_today_brief(db: AsyncSession = Depends(get_db)):
    """获取今天的市场简报"""
    brief = await get_brief_by_date(date.today(), db)
    return {
        "date": date.today().isoformat(),
        "brief": brief,
    }


@router.post("/generate", summary="手动触发生成简报")
async def api_generate_brief():
    """
    手动触发生成今日市场简报

    流程: 抓取行情 → 抓取新闻 → LLM 生成 → 存库
    """
    result = await generate_daily_brief()

    if not result.success:
        raise HTTPException(
            status_code=500,
            detail={
                "error": result.error,
                "date": result.date,
            },
        )

    return {
        "status": "success",
        "date": result.date,
        "headline": result.brief.headline if result.brief else None,
        "sentiment": result.brief.sentiment_label if result.brief else None,
        "market_temperature": result.brief.market_temperature if result.brief else None,
        "brief_version": result.brief.brief_version.model_dump() if result.brief else None,
        "detail_version": result.brief.detail_version.model_dump() if result.brief else None,
        "llm_model": result.llm_model,
        "token_usage": result.token_usage,
        "message": "简报生成成功",
    }


@router.get("/history", summary="获取历史简报列表")
async def api_brief_history(
    limit: int = 30,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
):
    """获取历史简报列表（摘要信息）"""
    return await get_brief_list(db, limit=limit, offset=offset)


@router.get("/{brief_date}", summary="获取指定日期简报")
async def api_brief_by_date(
    brief_date: date,
    db: AsyncSession = Depends(get_db),
):
    """根据日期获取完整简报"""
    brief = await get_brief_by_date(brief_date, db)

    if not brief:
        raise HTTPException(
            status_code=404,
            detail=f"{brief_date} 的简报尚未生成",
        )

    return {
        "date": brief_date.isoformat(),
        "brief": brief,
    }
