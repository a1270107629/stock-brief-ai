"""
app/schemas/__init__.py
市场数据结构化模型 - 用于 collector 输出和 service 间传递
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class IndexData(BaseModel):
    """指数行情"""
    code: str = Field(..., description="指数代码，如 000001")
    name: str = Field(..., description="指数名称，如 上证指数")
    close: float = Field(..., description="最新价/收盘价")
    change_pct: float = Field(..., description="涨跌幅(%)")
    change_amount: float = Field(0.0, description="涨跌额")
    volume: float = Field(0.0, description="成交量(手)")
    amount: float = Field(0.0, description="成交额(元)")


class SectorData(BaseModel):
    """板块行情"""
    name: str = Field(..., description="板块名称")
    change_pct: float = Field(..., description="涨跌幅(%)")
    lead_stock: str = Field("", description="领涨股")


class MarketStats(BaseModel):
    """市场涨跌统计"""
    up_count: int = Field(0, description="上涨家数")
    down_count: int = Field(0, description="下跌家数")
    flat_count: int = Field(0, description="平盘家数")
    limit_up_count: int = Field(0, description="涨停家数")
    limit_down_count: int = Field(0, description="跌停家数")
    total_count: int = Field(0, description="总数")


class MarketSnapshot(BaseModel):
    """市场快照 - collector 的标准化输出"""
    date: str = Field(..., description="日期 YYYY-MM-DD")
    indices: list[IndexData] = Field(default_factory=list, description="主要指数")
    stats: MarketStats = Field(default_factory=MarketStats, description="涨跌统计")
    hot_sectors: list[SectorData] = Field(default_factory=list, description="热门板块 Top10")
    source: str = Field("akshare", description="数据来源")
    error: str | None = Field(None, description="采集异常信息，None 表示正常")
