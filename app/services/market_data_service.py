"""
app/services/market_data_service.py
市场数据服务 - 封装 collector 调用，提供业务层统一入口
"""

from __future__ import annotations

import logging

from app.collectors.akshare_collector import fetch_market_snapshot
from app.schemas import MarketSnapshot

logger = logging.getLogger(__name__)


async def get_market_snapshot() -> MarketSnapshot:
    """
    获取最新市场快照

    此 service 层的价值：
    - 后续可在此增加缓存（同一天内不重复抓取）
    - 后续可在此聚合多个数据源
    - 后续可在此做数据校验和清洗
    """
    snapshot = await fetch_market_snapshot()

    if snapshot.error:
        logger.warning(f"市场快照存在异常: {snapshot.error}")

    return snapshot


def format_snapshot_for_prompt(snapshot: MarketSnapshot) -> str:
    """
    将市场快照格式化为 LLM prompt 中使用的文本块

    Returns:
        格式化后的市场数据文本
    """
    lines = [f"## 市场数据 ({snapshot.date})\n"]

    # 指数行情
    if snapshot.indices:
        lines.append("### 主要指数")
        for idx in snapshot.indices:
            sign = "+" if idx.change_pct >= 0 else ""
            amount_str = f"{idx.amount / 1e8:.0f}亿" if idx.amount else "N/A"
            lines.append(
                f"- {idx.name}({idx.code}): {idx.close:.2f}  "
                f"{sign}{idx.change_pct:.2f}%  成交额:{amount_str}"
            )
        lines.append("")

    # 涨跌统计
    s = snapshot.stats
    if s.total_count > 0:
        lines.append("### 涨跌统计")
        lines.append(
            f"- 上涨 {s.up_count} 家 / 下跌 {s.down_count} 家 / "
            f"平盘 {s.flat_count} 家 (共 {s.total_count} 家)"
        )
        lines.append(
            f"- 涨停 {s.limit_up_count} 家 / 跌停 {s.limit_down_count} 家"
        )
        # 涨跌比
        if s.down_count > 0:
            ratio = s.up_count / s.down_count
            lines.append(f"- 涨跌比: {ratio:.2f}")
        lines.append("")

    # 热门板块
    if snapshot.hot_sectors:
        lines.append("### 热门行业板块 (涨幅前10)")
        for i, sec in enumerate(snapshot.hot_sectors, 1):
            sign = "+" if sec.change_pct >= 0 else ""
            lead = f"  领涨: {sec.lead_stock}" if sec.lead_stock else ""
            lines.append(f"{i}. {sec.name}  {sign}{sec.change_pct:.2f}%{lead}")
        lines.append("")

    return "\n".join(lines)
