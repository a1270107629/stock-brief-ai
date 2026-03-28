"""
app/db/models.py
数据库模型定义
包含：market_briefs / stock_analyses / watchlists / job_runs
"""

from datetime import datetime, timezone

from sqlalchemy import Column, Integer, String, Text, DateTime, Date, Float, Boolean
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """ORM 基类"""
    pass


class MarketBrief(Base):
    """每日市场简报"""

    __tablename__ = "market_briefs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(Date, nullable=False, unique=True, index=True, comment="简报日期")

    # 市场概况数据（JSON 字符串存储）
    market_data = Column(Text, nullable=True, comment="市场行情原始数据 JSON")

    # AI 生成的简报内容（结构化 JSON）
    brief_content = Column(Text, nullable=False, comment="AI 生成的简报内容 JSON")

    # 元信息
    llm_model = Column(String(64), nullable=True, comment="使用的 LLM 模型")
    token_usage = Column(Integer, nullable=True, comment="token 消耗")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), comment="创建时间")

    def __repr__(self):
        return f"<MarketBrief date={self.date}>"


class StockAnalysis(Base):
    """个股 AI 分析"""

    __tablename__ = "stock_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(Date, nullable=False, index=True, comment="分析日期")
    stock_code = Column(String(16), nullable=False, index=True, comment="股票代码，如 000001")
    stock_name = Column(String(32), nullable=True, comment="股票名称")

    # 行情数据
    price = Column(Float, nullable=True, comment="当前价格")
    change_pct = Column(Float, nullable=True, comment="涨跌幅 %")
    volume = Column(Float, nullable=True, comment="成交量")

    # AI 分析结果（结构化 JSON）
    analysis_content = Column(Text, nullable=False, comment="AI 分析内容 JSON")

    # 元信息
    llm_model = Column(String(64), nullable=True, comment="使用的 LLM 模型")
    token_usage = Column(Integer, nullable=True, comment="token 消耗")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), comment="创建时间")

    def __repr__(self):
        return f"<StockAnalysis {self.stock_code} date={self.date}>"


class Watchlist(Base):
    """自选股列表"""

    __tablename__ = "watchlists"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stock_code = Column(String(16), nullable=False, unique=True, index=True, comment="股票代码")
    stock_name = Column(String(32), nullable=True, comment="股票名称")
    notes = Column(String(256), nullable=True, comment="备注")
    is_active = Column(Boolean, default=True, comment="是否启用分析")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), comment="添加时间")

    def __repr__(self):
        return f"<Watchlist {self.stock_code} {self.stock_name}>"


class JobRun(Base):
    """定时任务运行记录"""

    __tablename__ = "job_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_name = Column(String(64), nullable=False, index=True, comment="任务名称")
    status = Column(
        String(16), nullable=False, default="running",
        comment="任务状态: running / success / partial_success / failed"
    )
    started_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), comment="开始时间")
    finished_at = Column(DateTime, nullable=True, comment="结束时间")
    duration_seconds = Column(Float, nullable=True, comment="耗时（秒）")
    error_message = Column(Text, nullable=True, comment="错误信息")
    detail = Column(Text, nullable=True, comment="运行详情 JSON")

    def __repr__(self):
        return f"<JobRun {self.job_name} status={self.status}>"
