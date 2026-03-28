"""
app/collectors/news_collector.py
财经新闻采集器

功能：
1. 全市场财经新闻（财联社电报）
2. 个股相关新闻（东方财富个股新闻）
3. fallback 方案
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone

from app.schemas.brief import NewsItem

logger = logging.getLogger(__name__)


# ============================================================
# 全市场新闻
# ============================================================

def _fetch_news_from_akshare() -> list[NewsItem]:
    try:
        import akshare as ak
        df = ak.stock_info_global_cls()
        if df is None or df.empty:
            return []
        items = []
        for _, row in df.head(10).iterrows():
            items.append(NewsItem(
                title=str(row.get("标题", row.get("title", ""))),
                summary=str(row.get("内容", row.get("content", "")))[:200],
                source="财联社",
                url="",
                pub_date=str(row.get("发布时间", row.get("time", ""))),
            ))
        return items
    except Exception as e:
        logger.warning(f"AkShare 新闻获取失败，将使用 fallback: {e}")
        return []


def _get_fallback_news() -> list[NewsItem]:
    today = date.today().isoformat()
    return [
        NewsItem(
            title=f"{today} A股交易日，请关注盘后各大财经媒体的市场回顾",
            summary="当前未接入实时新闻源，简报将基于行情数据生成分析",
            source="系统提示",
            pub_date=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        ),
    ]


async def fetch_market_news() -> list[NewsItem]:
    loop = asyncio.get_running_loop()
    news = await loop.run_in_executor(None, _fetch_news_from_akshare)
    if news:
        logger.info(f"成功获取 {len(news)} 条新闻")
        return news
    logger.info("使用 fallback 新闻数据")
    return _get_fallback_news()


# ============================================================
# 个股新闻（Phase 3 新增）
# ============================================================

def _fetch_stock_news(stock_code: str, max_count: int = 3) -> list[NewsItem]:
    """
    获取个股相关新闻
    使用 ak.stock_news_em(symbol=code) —— 东方财富个股新闻
    """
    try:
        import akshare as ak
        df = ak.stock_news_em(symbol=stock_code)
        if df is None or df.empty:
            return []

        items = []
        for _, row in df.head(max_count).iterrows():
            items.append(NewsItem(
                title=str(row.get("新闻标题", "")),
                summary=str(row.get("新闻内容", ""))[:200],
                source=str(row.get("文章来源", "东方财富")),
                url=str(row.get("新闻链接", "")),
                pub_date=str(row.get("发布时间", "")),
            ))
        return items
    except Exception as e:
        logger.warning(f"获取 {stock_code} 个股新闻失败: {e}")
        return []


async def fetch_stock_news(stock_code: str, max_count: int = 3) -> list[NewsItem]:
    """异步入口：获取个股新闻"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _fetch_stock_news, stock_code, max_count)
