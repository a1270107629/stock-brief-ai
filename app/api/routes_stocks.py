"""
app/api/routes_stocks.py
自选股管理 + 个股分析 API 路由
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.services.watchlist_service import (
    get_watchlist,
    add_stock,
    remove_stock,
    batch_set_watchlist,
    get_active_codes,
)
from app.services.stock_analysis_service import analyze_watchlist, get_analyses_by_date


# ---- 请求模型 ----

class StockAddRequest(BaseModel):
    stock_code: str
    stock_name: str = ""
    notes: str = ""


class WatchlistSetRequest(BaseModel):
    """批量设置自选股"""
    codes: list[str]


# ---- 路由 ----

router = APIRouter(prefix="/api/stocks", tags=["自选股"])


@router.get("/", summary="获取自选股列表")
async def api_get_watchlist(db: AsyncSession = Depends(get_db)):
    items = await get_watchlist(db)
    return {"total": len(items), "items": items}


@router.post("/", summary="添加自选股")
async def api_add_stock(
    req: StockAddRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await add_stock(db, req.stock_code, req.stock_name, req.notes)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/{stock_code}", summary="删除自选股")
async def api_remove_stock(
    stock_code: str,
    db: AsyncSession = Depends(get_db),
):
    result = await remove_stock(db, stock_code)
    if not result["success"]:
        raise HTTPException(status_code=404, detail=result["message"])
    return result


@router.post("/watchlist", summary="批量设置自选股")
async def api_set_watchlist(
    req: WatchlistSetRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await batch_set_watchlist(db, req.codes)
    return result


@router.get("/analysis", summary="获取自选股分析结果")
async def api_get_analyses(
    analysis_date: date | None = None,
    db: AsyncSession = Depends(get_db),
):
    target = analysis_date or date.today()
    items = await get_analyses_by_date(db, target)
    return {"date": target.isoformat(), "total": len(items), "items": items}


@router.post("/analysis/generate", summary="手动触发自选股分析")
async def api_generate_analyses(db: AsyncSession = Depends(get_db)):
    codes = await get_active_codes(db)
    if not codes:
        raise HTTPException(status_code=400, detail="自选股列表为空，请先添加自选股")

    # 尝试从今日简报中提取市场上下文
    from app.services.brief_service import get_brief_by_date
    market_context = ""
    brief = await get_brief_by_date(date.today(), db)
    if brief and brief.get("brief_content"):
        bc = brief["brief_content"]
        headline = (bc.get("brief_version") or {}).get("headline", "")
        main_line = (bc.get("detail_version") or {}).get("main_line_summary", "")
        if headline:
            market_context = f"今日市场主线: {headline}。{main_line}"

    results = await analyze_watchlist(codes, market_context=market_context)

    success = sum(1 for r in results if r.success)
    summaries = []
    for r in results:
        if r.success and r.analysis:
            summaries.append({
                "stock_code": r.stock_code,
                "stock_name": r.stock_name,
                "stance": r.analysis.stance,
                "summary": r.analysis.summary,
            })
        else:
            summaries.append({
                "stock_code": r.stock_code,
                "error": r.error,
            })

    return {
        "status": "completed",
        "date": date.today().isoformat(),
        "total": len(results),
        "success": success,
        "failed": len(results) - success,
        "results": summaries,
    }
