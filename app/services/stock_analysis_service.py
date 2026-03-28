"""
app/services/stock_analysis_service.py
个股分析服务 - 批量分析核心编排

流程（每只股票）：
1. 获取实时行情 (stock_data_service)
2. 获取近5日K线 (stock_data_service)
3. 获取个股新闻 (news_service)
4. 格式化数据为 prompt
5. 调用 LLM 生成分析 (llm_service)
6. 校验 LLM 输出
7. 保存到数据库

关键约束：
- 单只股票分析失败不影响其他股票
- stance 只能是 bullish / watch / cautious
- 每只股票最多 3 条新闻
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone

from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import StockAnalysis
from app.db.session import async_session_factory
from app.prompts.stock_analysis_prompt import SYSTEM_PROMPT, build_stock_analysis_prompt
from app.schemas.stock import StockAnalysisContent, StockAnalysisResult, STANCE_LABELS
from app.services.llm_service import call_llm
from app.services.news_service import get_stock_news, format_stock_news_for_prompt
from app.services.stock_data_service import (
    get_stock_quote,
    get_stock_history,
    format_quote_for_prompt,
    format_history_for_prompt,
    cleanup,
)

logger = logging.getLogger(__name__)

VALID_STANCES = {"bullish", "watch", "cautious"}
NEGATIVE_NEWS_KEYWORDS = ("留置", "处罚", "调查", "诉讼", "减持", "亏损", "下滑", "终止", "违约")
POSITIVE_NEWS_KEYWORDS = ("增持", "回购", "分红", "预增", "签约", "中标", "增长", "突破", "合作")


def _log_stock_event(event: str, **fields) -> None:
    logger.info(json.dumps({"event": event, **fields}, ensure_ascii=False, default=str))


def _ensure_sentence(text: str | None, fallback: str = "") -> str:
    cleaned = str(text or fallback).strip()
    if not cleaned:
        return ""
    cleaned = cleaned.rstrip(" .。") if cleaned.endswith("...") else cleaned
    if cleaned and cleaned[-1] not in "。！？!?":
        cleaned += "。"
    return cleaned


def _infer_fallback_stance(quote, news: list) -> str:
    news_titles = " ".join(item.title for item in news if getattr(item, "title", ""))
    if any(keyword in news_titles for keyword in NEGATIVE_NEWS_KEYWORDS) or quote.change_pct <= -3:
        return "cautious"
    if any(keyword in news_titles for keyword in POSITIVE_NEWS_KEYWORDS) or quote.change_pct >= 3:
        return "bullish"
    return "watch"


def _build_relation_to_market(market_context: str, quote, stance: str) -> str:
    if market_context and stance == "bullish":
        return _ensure_sentence("个股走势与当日风险偏好回暖方向同向，但是否升级为主线核心仍需看成交与催化延续")
    if market_context and stance == "cautious":
        return _ensure_sentence("相较于当日强势主线，个股当前承接和催化都偏弱，短线更容易在轮动中掉队")
    if market_context:
        return _ensure_sentence("个股与当日主线并非完全脱节，但更多体现为跟随修复，持续性仍取决于后续量价配合")
    if quote.change_pct >= 0:
        return _ensure_sentence("当前走势偏跟随市场情绪修复，是否能进一步强化仍取决于自身催化")
    return _ensure_sentence("当前走势与市场主线联动不强，短线表现更依赖自身事件驱动")


def _build_stock_fallback_analysis(stock_code: str, quote, history: list, news: list, market_context: str = "") -> StockAnalysisContent:
    stance = _infer_fallback_stance(quote, news)
    latest_news = news[0].title if news else ""

    if stance == "bullish":
        core_view = _ensure_sentence(
            f"{quote.name}当日上涨{quote.change_pct:.2f}%，短线资金承接相对积极。"
            + (f"当前可见催化包括{latest_news}" if latest_news else "当前至少说明资金愿意继续交易该股弹性")
        )
        summary = "催化偏正面，短线偏多"
    elif stance == "cautious":
        core_view = _ensure_sentence(
            f"{quote.name}当日涨跌幅为{quote.change_pct:.2f}%，短线并未体现出明显强势。"
            + (f"同时最新新闻涉及{latest_news}，风险扰动仍需消化" if latest_news else "现阶段缺少足够催化，风险回报并不占优")
        )
        summary = "扰动未消化，短线谨慎"
    else:
        core_view = _ensure_sentence(
            f"{quote.name}当日涨跌幅为{quote.change_pct:.2f}%，更多体现为跟随盘面波动。"
            + (f"已知信息里较新的线索是{latest_news}" if latest_news else "当前暂未出现足以打破平衡的新增催化")
        )
        summary = "暂缺强催化，保持观察"

    bullish_factors = [
        _ensure_sentence(f"最新价为{quote.price:.2f}元，日内涨跌幅为{quote.change_pct:.2f}%"),
    ]
    if quote.amount:
        bullish_factors.append(_ensure_sentence(f"当日成交额约{quote.amount / 1e8:.2f}亿元，说明仍有资金参与"))
    if latest_news and any(keyword in latest_news for keyword in POSITIVE_NEWS_KEYWORDS):
        bullish_factors.append(_ensure_sentence(f"消息面出现“{latest_news}”等正向催化"))

    risk_factors = []
    if latest_news and any(keyword in latest_news for keyword in NEGATIVE_NEWS_KEYWORDS):
        risk_factors.append(_ensure_sentence(f"消息面存在“{latest_news}”等风险扰动"))
    risk_factors.append(_ensure_sentence("若后续成交无法继续放大，当前强弱判断容易快速反转"))
    if history:
        recent_high = max(item.high for item in history)
        risk_factors.append(_ensure_sentence(f"近5日高点约在{recent_high:.2f}元，若反复受阻，短线压力会加大"))

    watch_points = []
    if history:
        recent_high = max(item.high for item in history)
        recent_low = min(item.low for item in history)
        watch_points.append(_ensure_sentence(f"关注股价能否有效站稳{recent_high:.2f}元附近，或至少不跌破{recent_low:.2f}元一带"))
    else:
        watch_points.append(_ensure_sentence("关注后续量价是否继续共振，确认短线方向"))
    watch_points.append(_ensure_sentence("关注后续是否出现新的业绩、订单或产业催化"))
    if latest_news:
        watch_points.append(_ensure_sentence(f"关注“{latest_news}”后续是否有更明确落地信息"))

    return StockAnalysisContent(
        stance=stance,
        core_view=core_view,
        relation_to_market=_build_relation_to_market(market_context, quote, stance),
        bullish_factors=bullish_factors[:3],
        risk_factors=risk_factors[:3],
        watch_points=watch_points[:3],
        summary=summary,
    )


async def analyze_single_stock(
    stock_code: str,
    market_context: str = "",
) -> StockAnalysisResult:
    """
    分析单只股票（完整流水线）

    即使某些数据获取失败也会尽量生成分析，
    只有行情完全获取不到时才返回失败。
    """
    logger.info(f"开始分析 {stock_code}...")
    _log_stock_event("stock_analysis_started", stock_code=stock_code)

    # Step 1: 获取实时行情
    quote = await get_stock_quote(stock_code)
    if not quote:
        _log_stock_event("stock_analysis_failed", stock_code=stock_code, reason="quote_missing")
        return StockAnalysisResult(
            success=False,
            stock_code=stock_code,
            error=f"无法获取 {stock_code} 行情数据，可能代码无效",
        )

    # Step 2: 获取近5日K线
    history = await get_stock_history(stock_code, days=5)

    # Step 3: 获取个股新闻（最多3条）
    news = await get_stock_news(stock_code, max_count=3)

    # Step 4: 格式化 prompt
    quote_text = format_quote_for_prompt(quote)
    history_text = format_history_for_prompt(history)
    news_text = format_stock_news_for_prompt(news)
    user_prompt = build_stock_analysis_prompt(
        quote_text, history_text, news_text, market_context=market_context,
    )

    # Step 5: 调用 LLM
    llm_result = await call_llm(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        expect_json=True,
        max_retries=1,
        temperature=0.7,
    )

    fallback_used = False
    warning_message = None
    if not llm_result.success:
        fallback_used = True
        warning_message = f"LLM 生成失败，已改用模板化 fallback: {llm_result.error}"
        analysis = _build_stock_fallback_analysis(stock_code, quote, history, news, market_context)
        llm_model = llm_result.model or ""
        token_usage = llm_result.total_tokens
    else:
        # Step 6: 校验输出
        try:
            analysis = StockAnalysisContent(**llm_result.parsed_json)
            # 强制校验 stance
            if analysis.stance not in VALID_STANCES:
                analysis.stance = "watch"
            llm_model = llm_result.model
            token_usage = llm_result.total_tokens
        except Exception as e:
            fallback_used = True
            warning_message = f"LLM 输出校验失败，已改用模板化 fallback: {e}"
            analysis = _build_stock_fallback_analysis(stock_code, quote, history, news, market_context)
            llm_model = llm_result.model
            token_usage = llm_result.total_tokens

    logger.info(f"✅ {stock_code}({quote.name}) 分析完成: {analysis.stance}")
    _log_stock_event(
        "stock_analysis_completed",
        stock_code=stock_code,
        stock_name=quote.name,
        stance=analysis.stance,
        fallback_used=fallback_used,
        model=llm_model,
        token_usage=token_usage,
        warning=warning_message,
    )
    return StockAnalysisResult(
        success=True,
        stock_code=stock_code,
        stock_name=quote.name,
        quote=quote,
        analysis=analysis,
        llm_model=llm_model,
        token_usage=token_usage,
        error=warning_message,
    )


async def analyze_watchlist(
    stock_codes: list[str],
    target_date: date | None = None,
    market_context: str = "",
) -> list[StockAnalysisResult]:
    """
    批量分析自选股列表

    - 逐只分析，单只失败不影响其他
    - 分析结果自动保存到数据库
    - 结束后清理缓存
    """
    target_date = target_date or date.today()
    results = []
    _log_stock_event(
        "watchlist_analysis_started",
        date=target_date.isoformat(),
        total=len(stock_codes),
    )

    try:
        for code in stock_codes:
            try:
                result = await analyze_single_stock(code, market_context=market_context)
                results.append(result)

                # 成功则存库
                if result.success and result.analysis:
                    await _save_analysis_to_db(target_date, result)

            except Exception as e:
                logger.error(f"分析 {code} 异常: {e}", exc_info=True)
                _log_stock_event(
                    "stock_analysis_exception",
                    stock_code=code,
                    error=str(e),
                )
                results.append(StockAnalysisResult(
                    success=False,
                    stock_code=code,
                    error=f"分析过程异常: {str(e)}",
                ))
    finally:
        cleanup()

    success_count = sum(1 for r in results if r.success)
    fallback_count = sum(1 for r in results if r.success and r.error)
    logger.info(
        f"批量分析完成: {success_count}/{len(results)} 成功, "
        f"日期: {target_date}"
    )
    _log_stock_event(
        "watchlist_analysis_completed",
        date=target_date.isoformat(),
        success_count=success_count,
        total=len(results),
        fallback_count=fallback_count,
    )
    return results


async def _save_analysis_to_db(
    target_date: date,
    result: StockAnalysisResult,
) -> None:
    """保存分析结果到数据库（upsert）"""
    async with async_session_factory() as session:
        stmt = select(StockAnalysis).where(
            and_(
                StockAnalysis.date == target_date,
                StockAnalysis.stock_code == result.stock_code,
            )
        )
        db_result = await session.execute(stmt)
        existing = db_result.scalar_one_or_none()

        content_json = result.analysis.model_dump_json()

        if existing:
            existing.stock_name = result.stock_name
            existing.price = result.quote.price if result.quote else None
            existing.change_pct = result.quote.change_pct if result.quote else None
            existing.volume = result.quote.volume if result.quote else None
            existing.analysis_content = content_json
            existing.llm_model = result.llm_model
            existing.token_usage = result.token_usage
            existing.created_at = datetime.now(timezone.utc)
        else:
            record = StockAnalysis(
                date=target_date,
                stock_code=result.stock_code,
                stock_name=result.stock_name,
                price=result.quote.price if result.quote else None,
                change_pct=result.quote.change_pct if result.quote else None,
                volume=result.quote.volume if result.quote else None,
                analysis_content=content_json,
                llm_model=result.llm_model,
                token_usage=result.token_usage,
            )
            session.add(record)

        await session.commit()


async def get_analyses_by_date(
    db: AsyncSession,
    target_date: date,
) -> list[dict]:
    """获取指定日期的所有个股分析"""
    stmt = (
        select(StockAnalysis)
        .where(StockAnalysis.date == target_date)
        .order_by(StockAnalysis.stock_code)
    )
    result = await db.execute(stmt)
    records = result.scalars().all()

    items = []
    for r in records:
        try:
            analysis_data = json.loads(r.analysis_content)
        except json.JSONDecodeError:
            logger.warning(f"{r.stock_code} 的分析 JSON 解析失败，已按空结构兜底")
            analysis_data = {}
        # v1 -> v2 字段归一化
        if "core_view" not in analysis_data and "reason" in analysis_data:
            analysis_data["core_view"] = analysis_data["reason"]
        if "risk_factors" not in analysis_data and "risk" in analysis_data:
            analysis_data["risk_factors"] = [analysis_data["risk"]]
        if "bullish_factors" not in analysis_data:
            analysis_data["bullish_factors"] = []
        if "watch_points" not in analysis_data:
            analysis_data["watch_points"] = []
        # v2 -> v3 归一化
        if "relation_to_market" not in analysis_data:
            analysis_data["relation_to_market"] = ""
        # 映射 stance 标签
        stance = analysis_data.get("stance", "watch")
        if stance not in VALID_STANCES:
            stance = "watch"
            analysis_data["stance"] = stance
        items.append({
            "id": r.id,
            "date": r.date.isoformat(),
            "stock_code": r.stock_code,
            "stock_name": r.stock_name or "",
            "price": r.price,
            "change_pct": r.change_pct,
            "analysis": analysis_data,
            "stance_label": STANCE_LABELS.get(stance, "观察"),
            "llm_model": r.llm_model,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })
    return items
