"""
app/collectors/akshare_collector.py
AkShare 行情数据采集器

负责从 AkShare 获取：
1. A股主要指数（上证、深证、创业板）
2. 全市场涨跌分布统计
3. 热门行业板块 Top10
4. 个股实时行情
5. 个股近N日K线
"""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import date

import akshare as ak

from app.schemas import IndexData, SectorData, MarketStats, MarketSnapshot
from app.schemas.stock import StockQuote, StockDayLine

logger = logging.getLogger(__name__)

# 关注的主要指数
TARGET_INDICES = {
    "上证指数": "000001",
    "深证成指": "399001",
    "创业板指": "399006",
    "沪深300": "000300",
    "中证500": "000905",
}

# ============================================================
# 全市场数据（Phase 2 保留）
# ============================================================


def _fetch_indices() -> list[IndexData]:
    try:
        df = ak.stock_zh_index_spot_em()
        results = []
        for _, row in df.iterrows():
            name = row.get("名称", "")
            if name in TARGET_INDICES:
                results.append(IndexData(
                    code=str(row.get("代码", "")),
                    name=name,
                    close=float(row.get("最新价", 0) or 0),
                    change_pct=float(row.get("涨跌幅", 0) or 0),
                    change_amount=float(row.get("涨跌额", 0) or 0),
                    volume=float(row.get("成交量", 0) or 0),
                    amount=float(row.get("成交额", 0) or 0),
                ))
        return results
    except Exception as e:
        logger.error(f"获取指数行情失败: {e}", exc_info=True)
        return []


def _fetch_market_stats() -> MarketStats:
    try:
        df = ak.stock_zh_a_spot_em()
        total = len(df)
        change_col = "涨跌幅"
        df_valid = df.dropna(subset=[change_col])
        up = int((df_valid[change_col] > 0).sum())
        down = int((df_valid[change_col] < 0).sum())
        flat = int((df_valid[change_col] == 0).sum())
        limit_up = int((df_valid[change_col] >= 9.9).sum())
        limit_down = int((df_valid[change_col] <= -9.9).sum())
        return MarketStats(
            up_count=up, down_count=down, flat_count=flat,
            limit_up_count=limit_up, limit_down_count=limit_down, total_count=total,
        )
    except Exception as e:
        logger.error(f"获取涨跌统计失败: {e}", exc_info=True)
        return MarketStats()


def _fetch_hot_sectors(top_n: int = 10) -> list[SectorData]:
    try:
        df = ak.stock_board_industry_name_em()
        df_sorted = df.sort_values(by="涨跌幅", ascending=False).head(top_n)
        results = []
        for _, row in df_sorted.iterrows():
            results.append(SectorData(
                name=str(row.get("板块名称", "")),
                change_pct=float(row.get("涨跌幅", 0) or 0),
                lead_stock=str(row.get("领涨股票", "") or ""),
            ))
        return results
    except Exception as e:
        logger.error(f"获取热门板块失败: {e}", exc_info=True)
        return []


def _fetch_all() -> MarketSnapshot:
    errors = []
    indices = _fetch_indices()
    if not indices:
        errors.append("指数数据获取失败")
    stats = _fetch_market_stats()
    hot_sectors = _fetch_hot_sectors()
    error_msg = "; ".join(errors) if errors else None
    return MarketSnapshot(
        date=date.today().isoformat(), indices=indices, stats=stats,
        hot_sectors=hot_sectors, source="akshare", error=error_msg,
    )


async def fetch_market_snapshot() -> MarketSnapshot:
    loop = asyncio.get_running_loop()
    try:
        snapshot = await loop.run_in_executor(None, _fetch_all)
        logger.info(
            f"市场快照获取完成: {len(snapshot.indices)} 个指数, "
            f"{snapshot.stats.total_count} 只股票, "
            f"{len(snapshot.hot_sectors)} 个热门板块"
        )
        return snapshot
    except Exception as e:
        logger.error(f"市场快照获取异常: {e}", exc_info=True)
        return MarketSnapshot(date=date.today().isoformat(), error=str(e))


# ============================================================
# 个股数据（Phase 3 新增）
# ============================================================

# 全市场行情缓存（同一次批量分析中复用，避免重复调用）
_spot_cache = None
_spot_lock = threading.Lock()


def _get_spot_df():
    """获取或复用全市场实时行情 DataFrame（线程安全）"""
    global _spot_cache
    with _spot_lock:
        if _spot_cache is None:
            _spot_cache = ak.stock_zh_a_spot_em()
        return _spot_cache


def clear_spot_cache() -> None:
    """清除缓存（每次批量任务结束后调用）"""
    global _spot_cache
    with _spot_lock:
        _spot_cache = None


def _fetch_stock_quote(stock_code: str) -> StockQuote | None:
    """
    获取单只股票实时行情
    从全市场行情中按代码筛选（比逐只调用高效）
    """
    try:
        df = _get_spot_df()
        row = df[df["代码"] == stock_code]
        if row.empty:
            logger.warning(f"未找到股票 {stock_code}")
            return None
        r = row.iloc[0]
        return StockQuote(
            code=stock_code,
            name=str(r.get("名称", "")),
            price=float(r.get("最新价", 0) or 0),
            change_pct=float(r.get("涨跌幅", 0) or 0),
            change_amount=float(r.get("涨跌额", 0) or 0),
            volume=float(r.get("成交量", 0) or 0),
            amount=float(r.get("成交额", 0) or 0),
            turnover=float(r.get("换手率", 0) or 0),
            pe=float(r.get("市盈率-动态", 0) or 0),
            market_cap=float(r.get("总市值", 0) or 0),
            high=float(r.get("最高", 0) or 0),
            low=float(r.get("最低", 0) or 0),
            open=float(r.get("今开", 0) or 0),
        )
    except Exception as e:
        logger.error(f"获取 {stock_code} 行情失败: {e}", exc_info=True)
        return None


def _fetch_stock_history(stock_code: str, days: int = 5) -> list[StockDayLine]:
    """
    获取个股近N日K线
    使用 ak.stock_zh_a_hist() —— 东方财富个股历史行情
    """
    try:
        df = ak.stock_zh_a_hist(
            symbol=stock_code,
            period="daily",
            adjust="qfq",
        )
        if df is None or df.empty:
            return []

        # 取最近 N 条
        df_tail = df.tail(days)
        results = []
        for _, r in df_tail.iterrows():
            results.append(StockDayLine(
                date=str(r.get("日期", "")),
                open=float(r.get("开盘", 0) or 0),
                close=float(r.get("收盘", 0) or 0),
                high=float(r.get("最高", 0) or 0),
                low=float(r.get("最低", 0) or 0),
                volume=float(r.get("成交量", 0) or 0),
                change_pct=float(r.get("涨跌幅", 0) or 0),
            ))
        return results
    except Exception as e:
        logger.error(f"获取 {stock_code} K线失败: {e}", exc_info=True)
        return []


async def fetch_stock_quote(stock_code: str) -> StockQuote | None:
    """异步入口：获取个股实时行情"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _fetch_stock_quote, stock_code)


async def fetch_stock_history(stock_code: str, days: int = 5) -> list[StockDayLine]:
    """异步入口：获取个股近N日K线"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _fetch_stock_history, stock_code, days)
