"""
app/services/news_service.py
新闻服务 - 封装市场新闻与个股新闻
"""

from __future__ import annotations

import logging

from app.collectors.news_collector import fetch_market_news, fetch_stock_news
from app.schemas.brief import NewsItem

logger = logging.getLogger(__name__)


async def get_market_news() -> list[NewsItem]:
    """获取今日全市场新闻"""
    news = await fetch_market_news()
    logger.info(f"获取到 {len(news)} 条市场新闻")
    return news


async def get_stock_news(stock_code: str, max_count: int = 3) -> list[NewsItem]:
    """获取个股相关新闻"""
    news = await fetch_stock_news(stock_code, max_count)
    logger.info(f"获取到 {stock_code} 相关新闻 {len(news)} 条")
    return news


def format_news_for_prompt(news_items: list[NewsItem]) -> str:
    """将新闻列表格式化为 prompt 文本"""
    if not news_items:
        return "## 今日新闻\n\n暂无新闻数据\n"

    lines = ["## 今日财经新闻\n"]
    for i, item in enumerate(news_items, 1):
        lines.append(f"{i}. 【{item.source}】{item.title}")
        if item.summary:
            summary = item.summary[:150]
            if len(item.summary) > 150:
                summary += "..."
            lines.append(f"   {summary}")
        lines.append("")
    return "\n".join(lines)


def format_stock_news_for_prompt(news_items: list[NewsItem]) -> str:
    """将个股新闻格式化为 prompt 文本"""
    if not news_items:
        return "相关新闻: 近期暂无该股相关新闻"

    lines = ["相关新闻:"]
    for i, item in enumerate(news_items, 1):
        lines.append(f"  {i}. {item.title}")
        if item.summary:
            lines.append(f"     {item.summary[:100]}")
    return "\n".join(lines)
