"""
app/schemas/stock.py
个股分析相关结构化模型
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class StockQuote(BaseModel):
    """个股实时行情"""
    code: str = Field(..., description="股票代码")
    name: str = Field("", description="股票名称")
    price: float = Field(0.0, description="最新价")
    change_pct: float = Field(0.0, description="涨跌幅(%)")
    change_amount: float = Field(0.0, description="涨跌额")
    volume: float = Field(0.0, description="成交量(手)")
    amount: float = Field(0.0, description="成交额(元)")
    turnover: float = Field(0.0, description="换手率(%)")
    pe: float = Field(0.0, description="市盈率")
    market_cap: float = Field(0.0, description="总市值(元)")
    high: float = Field(0.0, description="最高价")
    low: float = Field(0.0, description="最低价")
    open: float = Field(0.0, description="开盘价")


class StockDayLine(BaseModel):
    """日K线单条记录"""
    date: str
    open: float
    close: float
    high: float
    low: float
    volume: float
    change_pct: float


class StockAnalysisContent(BaseModel):
    """LLM 生成的个股分析结构 v3"""
    stance: str = Field(..., description="观点：bullish / watch / cautious")
    core_view: str = Field(..., description="核心论点，最多2句话")
    relation_to_market: str = Field(..., description="与今日市场主线的关联分析")
    bullish_factors: list[str] = Field(..., description="1-3条具体看多因素")
    risk_factors: list[str] = Field(..., description="1-3条具体风险因素")
    watch_points: list[str] = Field(..., description="1-3条需要关注的信号或事件")
    summary: str = Field(..., description="一句话总结（20字以内）")


class StockAnalysisResult(BaseModel):
    """单只股票分析结果"""
    success: bool
    stock_code: str
    stock_name: str = ""
    quote: StockQuote | None = None
    analysis: StockAnalysisContent | None = None
    llm_model: str | None = None
    token_usage: int | None = None
    error: str | None = None


# stance 图标与文案映射
STANCE_META = {
    "bullish": {"emoji": "🟢", "label": "偏多"},
    "watch": {"emoji": "🟡", "label": "观察"},
    "cautious": {"emoji": "🔴", "label": "谨慎"},
}

STANCE_LABELS = {key: value["label"] for key, value in STANCE_META.items()}
