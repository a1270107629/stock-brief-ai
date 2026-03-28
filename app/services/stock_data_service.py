"""
app/services/stock_data_service.py
个股数据服务 - 封装 collector 调用
"""

from __future__ import annotations

import logging

from app.collectors.akshare_collector import (
    fetch_stock_quote,
    fetch_stock_history,
    clear_spot_cache,
)
from app.schemas.stock import StockQuote, StockDayLine

logger = logging.getLogger(__name__)


async def get_stock_quote(stock_code: str) -> StockQuote | None:
    """获取个股实时行情"""
    quote = await fetch_stock_quote(stock_code)
    if quote:
        logger.info(f"{stock_code}({quote.name}) 最新价={quote.price} 涨跌={quote.change_pct}%")
    else:
        logger.warning(f"{stock_code} 行情获取失败")
    return quote


async def get_stock_history(stock_code: str, days: int = 5) -> list[StockDayLine]:
    """获取个股近N日K线"""
    return await fetch_stock_history(stock_code, days)


def format_quote_for_prompt(quote: StockQuote) -> str:
    """格式化行情数据为 prompt 文本"""
    cap_str = ""
    if quote.market_cap:
        cap_str = f"  总市值:{quote.market_cap / 1e8:.0f}亿"
    return (
        f"股票: {quote.name}({quote.code})\n"
        f"最新价: {quote.price:.2f}  涨跌幅: {quote.change_pct:+.2f}%\n"
        f"今开: {quote.open:.2f}  最高: {quote.high:.2f}  最低: {quote.low:.2f}\n"
        f"成交额: {quote.amount / 1e8:.2f}亿  换手率: {quote.turnover:.2f}%"
        f"  市盈率: {quote.pe:.1f}{cap_str}"
    )


def format_history_for_prompt(history: list[StockDayLine]) -> str:
    """格式化K线数据为 prompt 文本"""
    if not history:
        return "近期K线数据: 暂无"

    lines = ["近5日走势:"]
    for d in history:
        sign = "+" if d.change_pct >= 0 else ""
        lines.append(
            f"  {d.date}: 收{d.close:.2f} {sign}{d.change_pct:.2f}% "
            f"(开{d.open:.2f} 高{d.high:.2f} 低{d.low:.2f})"
        )
    return "\n".join(lines)


def cleanup() -> None:
    """清理缓存，批量任务结束后调用"""
    clear_spot_cache()
