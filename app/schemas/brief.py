"""
app/schemas/brief.py
简报相关结构化模型 - LLM 输出 schema 和 API 响应
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas import IndexData, MarketStats, SectorData


class MustReadNews(BaseModel):
    """必读新闻条目"""

    title: str = Field(..., description="新闻标题")
    category: str = Field(..., description="分类: 宏观/板块/公司")
    impact: str = Field(..., description="一句话影响说明")


class KeyObservationItem(BaseModel):
    """detail_version 的关键观察模块"""

    title: str = Field(..., description="观察标题，6-12字")
    detail: str = Field(..., description="观察内容，必须包含完整的数据或事实")


class RiskWatchItem(BaseModel):
    """detail_version 的风险观察模块"""

    title: str = Field(..., description="风险标题，6-12字")
    market_impact: str = Field(
        ...,
        description="仅描述对市场交易结构、风格或风险偏好的影响，不写事件播报",
    )


class WatchlistHighlight(BaseModel):
    """首页/Telegram 公用的自选股摘要卡片"""

    stock_code: str = Field(..., description="股票代码")
    stock_name: str = Field(..., description="股票名称")
    stance: str = Field(..., description="观点：bullish / watch / cautious")
    stance_label: str = Field(..., description="观点中文标签")
    summary: str = Field(..., description="一句话摘要")
    core_view: str = Field(..., description="核心观点")
    relation_to_market: str = Field(..., description="与主线的关系")
    price: float | None = Field(None, description="最新价")
    change_pct: float | None = Field(None, description="涨跌幅")
    watch_point: str = Field("", description="最关键的关注点")
    bullish_factors: list[str] = Field(default_factory=list, description="详情层展示的积极因素")
    risk_factors: list[str] = Field(default_factory=list, description="详情层展示的风险因素")


class MarketSnapshotDetail(BaseModel):
    """首页 detail_version 的盘面快照"""

    indices: list[IndexData] = Field(default_factory=list)
    breadth: MarketStats = Field(default_factory=MarketStats)
    hot_sectors: list[SectorData] = Field(default_factory=list)


class BriefVersion(BaseModel):
    """摘要版晨报：Telegram + 首页顶部摘要"""

    headline: str = Field(..., description="状态型标题，25字以内")
    market_temperature: str = Field(..., description="盘面温度，4-8字")
    sentiment_label: str = Field(..., description="市场情绪：偏多/中性/偏谨慎")
    style: str = Field("", description="盘面风格标签")
    summary_line: str = Field(..., description="一句话摘要，不要残留模板字段")
    key_points: list[str] = Field(
        default_factory=list,
        description="3条完整摘要 bullet，不允许半截句或半截数字",
    )
    watchlist_highlights: list[WatchlistHighlight] = Field(
        default_factory=list,
        description="按与主线相关度和当日辨识度排序的自选股摘要",
    )
    risk_tip: str = Field(..., description="单条风险提示，只描述市场影响")


class DetailVersion(BaseModel):
    """首页完整展示版本"""

    market_snapshot: MarketSnapshotDetail = Field(default_factory=MarketSnapshotDetail)
    main_line_summary: str = Field(..., description="主线总结，2-4句")
    key_observations: list[KeyObservationItem] = Field(
        default_factory=list,
        description="3条栏目化关键观察",
    )
    watchlist_highlights: list[WatchlistHighlight] = Field(
        default_factory=list,
        description="卡片化自选股摘要",
    )
    risk_watch: list[RiskWatchItem] = Field(
        default_factory=list,
        description="2条风险观察，聚焦市场交易影响",
    )
    must_read_news: list[MustReadNews] = Field(
        default_factory=list,
        description="最多3条必读新闻",
    )


class MarketBriefContent(BaseModel):
    """最终存储与渲染使用的晨报结构"""

    brief_version: BriefVersion
    detail_version: DetailVersion

    @property
    def headline(self) -> str:
        return self.brief_version.headline

    @property
    def market_temperature(self) -> str:
        return self.brief_version.market_temperature

    @property
    def sentiment_label(self) -> str:
        return self.brief_version.sentiment_label

    @property
    def sentiment_summary(self) -> str:
        return self.brief_version.summary_line

    @property
    def style(self) -> str:
        return self.brief_version.style

    @property
    def main_line(self) -> str:
        return self.detail_version.main_line_summary

    @property
    def key_observations(self) -> list[str]:
        return [item.detail for item in self.detail_version.key_observations]

    @property
    def risk_watch(self) -> list[str]:
        return [item.market_impact for item in self.detail_version.risk_watch]

    @property
    def must_read_news(self) -> list[MustReadNews]:
        return self.detail_version.must_read_news


class NewsItem(BaseModel):
    """新闻条目"""

    title: str = Field(..., description="新闻标题")
    summary: str = Field("", description="新闻摘要")
    source: str = Field("", description="来源")
    url: str = Field("", description="链接")
    pub_date: str = Field("", description="发布时间")


class BriefGenerateResult(BaseModel):
    """简报生成结果"""

    success: bool
    date: str
    brief: MarketBriefContent | None = None
    llm_model: str | None = None
    token_usage: int | None = None
    fallback_used: bool = False
    error: str | None = None
