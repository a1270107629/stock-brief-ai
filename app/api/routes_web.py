"""
app/api/routes_web.py
Web 页面路由 - 首页、自选股、历史记录
"""

from datetime import date

from fastapi import APIRouter, Request, Depends
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import BASE_DIR
from app.db.session import get_db
from app.services.brief_service import (
    get_brief_by_date,
    get_brief_list,
    inject_watchlist_highlights,
)
from app.services.watchlist_service import get_watchlist
from app.services.stock_analysis_service import get_analyses_by_date

router = APIRouter(tags=["页面"])

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


@router.get("/", summary="首页 - 今日市场简报")
async def index(request: Request, db: AsyncSession = Depends(get_db)):
    today = date.today()
    brief = await get_brief_by_date(today, db)
    analyses = await get_analyses_by_date(db, today)
    brief = inject_watchlist_highlights(brief, analyses)
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "page_title": "今日简报",
            "today": today.isoformat(),
            "brief": brief,
            "analyses": analyses,
        },
    )


@router.get("/stocks", summary="自选股管理与分析")
async def stocks_page(
    request: Request,
    analysis_date: date | None = None,
    db: AsyncSession = Depends(get_db),
):
    target = analysis_date or date.today()
    watchlist_items = await get_watchlist(db)
    analyses = await get_analyses_by_date(db, target)

    return templates.TemplateResponse(
        "stocks.html",
        {
            "request": request,
            "page_title": "自选股",
            "watchlist": watchlist_items,
            "analyses": analyses,
            "analysis_date": target.isoformat(),
        },
    )


@router.get("/history", summary="历史简报")
async def history_page(request: Request, db: AsyncSession = Depends(get_db)):
    result = await get_brief_list(db, limit=30)
    return templates.TemplateResponse(
        "history.html",
        {
            "request": request,
            "page_title": "历史记录",
            "briefs": result["items"],
            "total": result["total"],
        },
    )


@router.get("/brief/{brief_date}", summary="查看指定日期简报")
async def brief_detail_page(
    brief_date: date,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    brief = await get_brief_by_date(brief_date, db)
    analyses = await get_analyses_by_date(db, brief_date)
    brief = inject_watchlist_highlights(brief, analyses)
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "page_title": f"{brief_date} 简报",
            "today": brief_date.isoformat(),
            "brief": brief,
            "analyses": analyses,
        },
    )
