"""
app/services/brief_service.py
简报生成服务 - 核心业务编排

流程：
1. 获取市场数据 (market_data_service)
2. 获取新闻数据 (news_service)
3. 格式化为 prompt 文本
4. 调用 LLM 生成简报
5. 组装为 brief_version + detail_version
6. 存入数据库
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MarketBrief
from app.db.session import async_session_factory
from app.prompts.market_brief_prompt import SYSTEM_PROMPT, build_brief_prompt
from app.schemas import MarketSnapshot
from app.schemas.brief import BriefGenerateResult, MarketBriefContent
from app.schemas.stock import STANCE_LABELS
from app.services.llm_service import call_llm
from app.services.market_data_service import get_market_snapshot, format_snapshot_for_prompt
from app.services.news_service import get_market_news, format_news_for_prompt

logger = logging.getLogger(__name__)

SENTENCE_END_RE = re.compile(r"[。！？!?]$")
MARKET_NO_DATA_FALLBACK = "今日可用市场数据有限，先基于已获取到的盘面信息做简版结论。"


def _log_event(event: str, **fields) -> None:
    """输出结构化关键路径日志。"""
    logger.info(json.dumps({"event": event, **fields}, ensure_ascii=False, default=str))


def _clean_text(text: str | None) -> str:
    """清理模板残留与多余空白。"""
    if text is None:
        return ""

    cleaned = str(text).strip()
    for token in ("从新闻面看", "新闻面显示", "新闻面：", "新闻面:", "新闻面"):
        cleaned = cleaned.replace(token, "")
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"[，,；;:：、\s]+$", "", cleaned)
    return cleaned.strip()


def _clean_headline(text: str | None) -> str:
    """标题保留状态表达，去掉明显模板前缀。"""
    cleaned = _clean_text(text)
    cleaned = re.sub(r"^(A股晨报|市场晨报|今日晨报)[:：]?\s*", "", cleaned)
    return cleaned


def _ensure_sentence(text: str | None, fallback: str = "") -> str:
    """确保输出为完整句，避免残句或半截数字。"""
    cleaned = _clean_text(text) or _clean_text(fallback)
    cleaned = re.sub(r"(?:\.\.\.|…+)$", "", cleaned).strip()
    if not cleaned:
        return ""
    if not SENTENCE_END_RE.search(cleaned):
        cleaned += "。"
    return cleaned


def _first_complete_sentence(text: str | None) -> str:
    """提取首个完整句子，避免粗暴截断。"""
    cleaned = _clean_text(text)
    if not cleaned:
        return ""

    match = re.match(r"(.+?[。！？])", cleaned)
    if match:
        return match.group(1)
    return _ensure_sentence(cleaned)


def _safe_ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _has_market_context(market_data: dict | None) -> bool:
    market_data = market_data or {}
    stats = market_data.get("stats") or {}
    return bool(
        market_data.get("indices")
        or market_data.get("hot_sectors")
        or stats.get("total_count")
    )


def _infer_sentiment_label(market_data: dict | None) -> str:
    stats = (market_data or {}).get("stats") or {}
    total = stats.get("total_count") or 0
    up_count = stats.get("up_count") or 0
    down_count = stats.get("down_count") or 0

    if total <= 0:
        return "中性"
    up_ratio = _safe_ratio(up_count, total)
    down_ratio = _safe_ratio(down_count, total)
    if up_ratio >= 0.62:
        return "偏多"
    if down_ratio >= 0.62:
        return "偏谨慎"
    return "中性"


def _infer_market_temperature(market_data: dict | None) -> str:
    market_data = market_data or {}
    stats = market_data.get("stats") or {}
    total = stats.get("total_count") or 0
    up_count = stats.get("up_count") or 0
    down_count = stats.get("down_count") or 0
    hot_sectors = market_data.get("hot_sectors") or []

    if total > 0:
        up_ratio = _safe_ratio(up_count, total)
        down_ratio = _safe_ratio(down_count, total)
        if up_ratio >= 0.68:
            return "普涨扩散"
        if down_ratio >= 0.68:
            return "偏弱承压"
        if abs(up_count - down_count) <= max(total * 0.08, 200):
            return "分化震荡"
    if len(hot_sectors) >= 3:
        return "轮动活跃"
    return "震荡整理"


def _infer_style(market_data: dict | None) -> str:
    market_data = market_data or {}
    indices = market_data.get("indices") or []
    hot_sectors = market_data.get("hot_sectors") or []
    if len(indices) >= 2:
        best_index = max(indices, key=lambda item: item.get("change_pct", 0))
        if "500" in best_index.get("name", "") or "1000" in best_index.get("name", ""):
            return "高低切换"
    if len(hot_sectors) >= 3:
        return "主线扩散"
    return "分化轮动"


def _infer_headline(market_data: dict | None) -> str:
    market_data = market_data or {}
    sentiment = _infer_sentiment_label(market_data)
    hot_sectors = market_data.get("hot_sectors") or []
    top_names = [item.get("name", "") for item in hot_sectors[:2] if item.get("name")]

    if sentiment == "偏多" and len(top_names) >= 2:
        return f"风险偏好回暖，{top_names[0]}与{top_names[1]}方向活跃"
    if sentiment == "偏多":
        return "风险偏好修复，盘面延续普涨扩散"
    if sentiment == "偏谨慎":
        return "风险偏好回落，市场转向防御整理"
    if top_names:
        return f"热点轮动加快，{top_names[0]}方向相对活跃"
    return "热点切换加快，市场维持震荡整理"


def _build_main_line_fallback(market_data: dict | None, news_items: list | None) -> str:
    market_data = market_data or {}
    indices = market_data.get("indices") or []
    stats = market_data.get("stats") or {}
    hot_sectors = market_data.get("hot_sectors") or []
    parts: list[str] = []

    if indices:
        best_index = max(indices, key=lambda item: item.get("change_pct", 0))
        worst_index = min(indices, key=lambda item: item.get("change_pct", 0))
        parts.append(
            _ensure_sentence(
                f"{best_index.get('name', '主要指数')}表现相对占优，涨幅为{best_index.get('change_pct', 0):.2f}%，"
                f"而{worst_index.get('name', '另一指数')}涨跌幅为{worst_index.get('change_pct', 0):.2f}%"
            )
        )

    if stats.get("total_count"):
        parts.append(
            _ensure_sentence(
                f"两市上涨{stats.get('up_count', 0)}家、下跌{stats.get('down_count', 0)}家，"
                f"短线情绪整体呈现{_infer_sentiment_label(market_data)}特征"
            )
        )

    if hot_sectors:
        sector_names = "、".join(
            item.get("name", "") for item in hot_sectors[:3] if item.get("name")
        )
        if sector_names:
            parts.append(_ensure_sentence(f"板块层面以{sector_names}等方向更为活跃，资金仍在围绕强势分支做集中交易"))

    if not parts and news_items:
        parts.append(_ensure_sentence("市场数据暂不完整，但现有新闻与盘面线索显示资金仍在围绕阶段性强势方向博弈"))

    if not parts:
        parts.append(_ensure_sentence(MARKET_NO_DATA_FALLBACK))

    return " ".join(part for part in parts if part)


def _build_fallback_key_observations(market_data: dict | None) -> list[dict]:
    market_data = market_data or {}
    indices = market_data.get("indices") or []
    stats = market_data.get("stats") or {}
    hot_sectors = market_data.get("hot_sectors") or []
    items: list[dict] = []

    if indices:
        best_index = max(indices, key=lambda item: item.get("change_pct", 0))
        items.append({
            "title": "指数强弱",
            "detail": _ensure_sentence(
                f"{best_index.get('name', '主要指数')}涨幅居前，录得{best_index.get('change_pct', 0):.2f}%，"
                "说明资金优先回流到当日弹性更高的指数方向"
            ),
        })

    if stats.get("total_count"):
        items.append({
            "title": "市场广度",
            "detail": _ensure_sentence(
                f"上涨家数为{stats.get('up_count', 0)}家，下跌家数为{stats.get('down_count', 0)}家，"
                f"涨跌比约为{_safe_ratio(stats.get('up_count', 0), max(stats.get('down_count', 0), 1)):.2f}"
            ),
        })

    if hot_sectors:
        leaders = "、".join(item.get("name", "") for item in hot_sectors[:3] if item.get("name"))
        items.append({
            "title": "板块聚焦",
            "detail": _ensure_sentence(f"{leaders}位于涨幅前列，说明资金仍在围绕高辨识度主线做扩散交易"),
        })

    if not items:
        items.append({
            "title": "数据状态",
            "detail": _ensure_sentence(MARKET_NO_DATA_FALLBACK),
        })

    filler_texts = [
        "当前可用数据有限，后续仍需结合次日盘面确认主线持续性",
        "若后续指数与板块数据补齐，市场广度和风格切换仍需重新验证",
        "在缺少更多盘面细节时，短线判断应更重视高辨识度方向的承接表现",
    ]
    while len(items) < 3:
        items.append({
            "title": f"观察{len(items) + 1}",
            "detail": _ensure_sentence(filler_texts[len(items) - 1]),
        })

    return items[:3]


def _build_fallback_risk_watch(market_data: dict | None, news_items: list | None, data_error: str | None = None) -> list[dict]:
    market_data = market_data or {}
    hot_sectors = market_data.get("hot_sectors") or []
    items = []

    items.append({
        "title": "主线持续性待验",
        "market_impact": _ensure_sentence(
            "若领涨方向次日无法继续获得增量资金承接，盘面可能从普涨扩散回到局部轮动，强势板块的溢价也会明显收敛"
        ),
    })

    if data_error:
        items.append({
            "title": "数据缺口扰动",
            "market_impact": _ensure_sentence(
                "部分市场数据缺失会放大短线判断偏差，资金更可能先回到高流动性方向，降低题材扩散的持续性"
            ),
        })
    elif news_items:
        items.append({
            "title": "外部扰动反复",
            "market_impact": _ensure_sentence(
                "若宏观或产业催化继续反复，资金可能在主线与防御板块之间快速切换，导致盘面节奏由扩散转为分化"
            ),
        })
    elif hot_sectors:
        items.append({
            "title": "板块轮动过快",
            "market_impact": _ensure_sentence(
                "当前强势板块若缺少新增催化，短线资金容易转向次级分支，市场赚钱效应会从集中扩散转为高频切换"
            ),
        })
    else:
        items.append({
            "title": "情绪确认不足",
            "market_impact": _ensure_sentence(
                "在缺少更多验证数据时，资金更可能维持试探性博弈，指数与题材的同步性也会减弱"
            ),
        })

    return items[:2]


def _classify_news_category(title: str) -> str:
    title = _clean_text(title)
    if any(keyword in title for keyword in ("央行", "财政", "美联储", "伊朗", "美国", "关税", "地缘", "经济")):
        return "宏观"
    if any(keyword in title for keyword in ("公司", "股份", "业绩", "回购", "分红", "停牌", "公告")):
        return "公司"
    return "板块"


def _build_fallback_news_items(news_items: list | None) -> list[dict]:
    normalized = []
    for item in news_items or []:
        title = _clean_text(getattr(item, "title", ""))
        if not title:
            continue
        normalized.append({
            "title": title,
            "category": _classify_news_category(title),
            "impact": _ensure_sentence("相关影响仍需结合次日盘面承接情况继续验证"),
        })
    return normalized[:3]


def _normalize_observation_items(items: list | None) -> list[dict]:
    normalized = []
    for index, item in enumerate(items or [], start=1):
        if isinstance(item, dict):
            title = _clean_text(item.get("title") or item.get("label")) or f"观察{index}"
            detail = _ensure_sentence(
                item.get("detail") or item.get("content") or item.get("text")
            )
        else:
            title = f"观察{index}"
            detail = _ensure_sentence(item)
        if detail:
            normalized.append({"title": title, "detail": detail})
    return normalized[:3]


def _normalize_risk_items(items: list | None) -> list[dict]:
    normalized = []
    for index, item in enumerate(items or [], start=1):
        if isinstance(item, dict):
            title = _clean_text(item.get("title")) or f"风险{index}"
            impact = _ensure_sentence(
                item.get("market_impact") or item.get("impact") or item.get("content")
            )
        else:
            title = f"风险{index}"
            impact = _ensure_sentence(item)
        if impact:
            normalized.append({"title": title, "market_impact": impact})
    return normalized[:2]


def _normalize_news_items(items: list | None) -> list[dict]:
    normalized = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"))
        if not title:
            continue
        normalized.append({
            "title": title,
            "category": _clean_text(item.get("category")) or _classify_news_category(title),
            "impact": _ensure_sentence(item.get("impact"), "相关影响仍需结合后续盘面验证"),
        })
    return normalized[:3]


def _normalize_key_points(items: list | None) -> list[str]:
    normalized = []
    for item in items or []:
        if isinstance(item, dict):
            text = _ensure_sentence(item.get("text") or item.get("detail") or item.get("content"))
        else:
            text = _ensure_sentence(item)
        if text:
            normalized.append(text)
    return normalized[:3]


def _build_market_snapshot_detail(market_data: dict | None) -> dict:
    market_data = market_data or {}
    return {
        "indices": market_data.get("indices") or [],
        "breadth": market_data.get("stats") or {},
        "hot_sectors": (market_data.get("hot_sectors") or [])[:6],
    }


def _watchlist_relevance_score(item: dict) -> float:
    relation = _clean_text(item.get("relation_to_market"))
    stance = item.get("stance") or "watch"
    change_pct = abs(item.get("change_pct") or 0)

    score = 0.0
    if any(keyword in relation for keyword in ("直接受益", "高度相关", "主线核心", "主线龙头", "共振")):
        score += 40
    elif any(keyword in relation for keyword in ("受益", "相关", "同向", "一致")):
        score += 24
    elif any(keyword in relation for keyword in ("承压", "受损", "逆风")):
        score += 20

    if "主线" in relation:
        score += 10
    if any(keyword in relation for keyword in ("关联较弱", "关联弱", "走势独立", "相对独立", "独立")):
        score -= 8

    score += min(change_pct, 10) * 2
    score += {"bullish": 10, "cautious": 8, "watch": 0}.get(stance, 0)
    return score


def sort_watchlist_highlights(items: list[dict]) -> list[dict]:
    """按主线相关度 + 当日辨识度排序。"""
    return sorted(
        items,
        key=lambda item: (
            -_watchlist_relevance_score(item),
            -abs(item.get("change_pct") or 0),
            item.get("stock_code", ""),
        ),
    )


def build_watchlist_highlights(analyses: list[dict], limit: int = 3) -> list[dict]:
    """从个股分析结果中构建摘要卡片。"""
    highlights = []
    for item in analyses:
        analysis = item.get("analysis") or {}
        watch_points = analysis.get("watch_points") or []
        bullish_factors = [
            _ensure_sentence(factor) for factor in (analysis.get("bullish_factors") or []) if _clean_text(factor)
        ]
        risk_factors = [
            _ensure_sentence(factor) for factor in (analysis.get("risk_factors") or []) if _clean_text(factor)
        ]
        stance = analysis.get("stance", "watch")
        if stance not in STANCE_LABELS:
            stance = "watch"
        highlight = {
            "stock_code": item.get("stock_code", ""),
            "stock_name": item.get("stock_name", "") or "未命名标的",
            "stance": stance,
            "stance_label": STANCE_LABELS.get(stance, "观察"),
            "summary": _ensure_sentence(analysis.get("summary"), "短线暂以跟踪为主"),
            "core_view": _ensure_sentence(analysis.get("core_view"), "当前缺少足够信息形成更明确判断"),
            "relation_to_market": _ensure_sentence(
                analysis.get("relation_to_market"),
                "与今日主线的直接联动暂不明显，更多取决于自身催化和资金承接",
            ),
            "price": item.get("price"),
            "change_pct": item.get("change_pct"),
            "watch_point": _ensure_sentence(watch_points[0], "后续重点看量价与催化是否继续共振") if watch_points else "后续重点看量价与催化是否继续共振。",
            "bullish_factors": bullish_factors[:3],
            "risk_factors": risk_factors[:3],
        }
        highlights.append(highlight)

    return sort_watchlist_highlights(highlights)[:limit]


def _normalize_watchlist_highlights(items: list[dict] | None) -> list[dict]:
    normalized = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        stance = item.get("stance") or "watch"
        if stance not in STANCE_LABELS:
            stance = "watch"
        normalized.append({
            "stock_code": _clean_text(item.get("stock_code")),
            "stock_name": _clean_text(item.get("stock_name")) or "未命名标的",
            "stance": stance,
            "stance_label": STANCE_LABELS.get(stance, "观察"),
            "summary": _ensure_sentence(item.get("summary"), "短线暂以跟踪为主"),
            "core_view": _ensure_sentence(item.get("core_view"), "当前缺少足够信息形成更明确判断"),
            "relation_to_market": _ensure_sentence(
                item.get("relation_to_market"),
                "与今日主线的直接联动暂不明显，更多取决于自身催化和资金承接",
            ),
            "price": item.get("price"),
            "change_pct": item.get("change_pct"),
            "watch_point": _ensure_sentence(item.get("watch_point"), "后续重点看量价与催化是否继续共振"),
            "bullish_factors": [
                _ensure_sentence(factor) for factor in (item.get("bullish_factors") or []) if _clean_text(factor)
            ][:3],
            "risk_factors": [
                _ensure_sentence(factor) for factor in (item.get("risk_factors") or []) if _clean_text(factor)
            ][:3],
        })
    return normalized


def normalize_brief_content(
    raw: dict | MarketBriefContent | None,
    market_data: dict | None = None,
    watchlist_highlights: list[dict] | None = None,
    news_items: list | None = None,
) -> dict:
    """
    将历史扁平结构与新结构统一归一化为最终 brief schema。

    - 旧版记录自动升级为 brief_version + detail_version
    - market_snapshot 由市场原始数据注入
    - watchlist_highlights 由个股分析结果注入
    """
    if isinstance(raw, MarketBriefContent):
        raw = raw.model_dump()
    raw = raw or {}

    if "brief_version" in raw and "detail_version" in raw:
        brief_raw = raw.get("brief_version") or {}
        detail_raw = raw.get("detail_version") or {}
    else:
        brief_raw = {}
        detail_raw = {}

    market_data = market_data or {}
    headline = _clean_headline(
        brief_raw.get("headline") or raw.get("headline") or raw.get("summary")
    ) or _infer_headline(market_data)
    market_temperature = _clean_text(
        brief_raw.get("market_temperature") or raw.get("market_temperature") or raw.get("style")
    ) or _infer_market_temperature(market_data)
    sentiment_label = _clean_text(
        brief_raw.get("sentiment_label") or raw.get("sentiment_label") or raw.get("sentiment")
    ) or _infer_sentiment_label(market_data)
    style = _clean_text(brief_raw.get("style") or raw.get("style")) or _infer_style(market_data)

    main_line_summary = _clean_text(
        detail_raw.get("main_line_summary") or raw.get("main_line")
    )
    if not main_line_summary:
        parts = []
        if raw.get("index_review"):
            parts.append(_clean_text(raw.get("index_review")))
        if raw.get("sector_highlight"):
            parts.append(_clean_text(raw.get("sector_highlight")))
        main_line_summary = " ".join(part for part in parts if part)
    main_line_summary = _ensure_sentence(
        main_line_summary,
        _build_main_line_fallback(market_data, news_items),
    )

    detail_observations = _normalize_observation_items(
        detail_raw.get("key_observations") or raw.get("key_observations") or raw.get("key_points")
    )
    if not detail_observations:
        detail_observations = _build_fallback_key_observations(market_data)

    detail_risks = _normalize_risk_items(
        detail_raw.get("risk_watch") or raw.get("risk_watch") or raw.get("risks")
    )
    if not detail_risks and raw.get("risk_notes"):
        detail_risks = _normalize_risk_items([raw.get("risk_notes")])
    if not detail_risks:
        detail_risks = _build_fallback_risk_watch(
            market_data,
            news_items,
            data_error=market_data.get("error"),
        )

    brief_key_points = _normalize_key_points(brief_raw.get("key_points"))
    if not brief_key_points:
        brief_key_points = [item["detail"] for item in detail_observations[:3]]
    if not brief_key_points:
        brief_key_points = [
            _ensure_sentence("当前可用数据有限，盘面判断以已获取到的信息为准"),
            _ensure_sentence("若后续增量数据补齐，主线强弱和市场广度仍需再次确认"),
            _ensure_sentence("当前输出已自动走稳定降级结构，避免页面与推送出现空字段"),
        ]

    summary_line = _ensure_sentence(
        brief_raw.get("summary_line") or raw.get("sentiment_summary")
    ) or _first_complete_sentence(main_line_summary) or _ensure_sentence(_build_main_line_fallback(market_data, news_items))

    risk_tip = _ensure_sentence(
        brief_raw.get("risk_tip") or (detail_risks[0]["market_impact"] if detail_risks else "")
    ) or _ensure_sentence("若主线承接不足，盘面可能重新回到高频轮动与局部博弈")

    existing_highlights = (
        watchlist_highlights
        if watchlist_highlights is not None
        else detail_raw.get("watchlist_highlights")
        or brief_raw.get("watchlist_highlights")
        or []
    )
    sorted_highlights = sort_watchlist_highlights(_normalize_watchlist_highlights(existing_highlights))

    normalized = {
        "brief_version": {
            "headline": headline,
            "market_temperature": market_temperature,
            "sentiment_label": sentiment_label,
            "style": style,
            "summary_line": summary_line,
            "key_points": brief_key_points,
            "watchlist_highlights": sorted_highlights[:3],
            "risk_tip": risk_tip,
        },
        "detail_version": {
            "market_snapshot": _build_market_snapshot_detail(market_data),
            "main_line_summary": main_line_summary,
            "key_observations": detail_observations,
            "watchlist_highlights": sorted_highlights,
            "risk_watch": detail_risks,
            "must_read_news": _normalize_news_items(
                detail_raw.get("must_read_news") or raw.get("must_read_news")
            ) or _build_fallback_news_items(news_items),
        },
    }

    return MarketBriefContent(**normalized).model_dump()


def inject_watchlist_highlights(brief: dict | None, analyses: list[dict]) -> dict | None:
    """在渲染前把排序后的自选股摘要注入双层结构。"""
    if not brief:
        return None

    updated = dict(brief)
    updated["brief_content"] = normalize_brief_content(
        brief.get("brief_content"),
        market_data=brief.get("market_data"),
        watchlist_highlights=build_watchlist_highlights(analyses, limit=len(analyses)),
    )
    return updated


def _build_template_brief_content(
    snapshot: MarketSnapshot,
    news_items: list | None = None,
) -> MarketBriefContent:
    """在 LLM 失败或数据不足时生成模板化简报。"""
    normalized = normalize_brief_content(
        raw={},
        market_data=snapshot.model_dump(),
        news_items=news_items,
    )
    return MarketBriefContent(**normalized)


def _load_json_payload(payload: str | None) -> dict:
    if not payload:
        return {}
    try:
        loaded = json.loads(payload)
        return loaded if isinstance(loaded, dict) else {}
    except json.JSONDecodeError:
        logger.warning("数据库中的 JSON 字段解析失败，已按空结构兜底")
        return {}


async def generate_daily_brief(
    target_date: date | None = None,
) -> BriefGenerateResult:
    """
    生成每日市场简报（完整流水线）
    """
    target_date = target_date or date.today()
    date_str = target_date.isoformat()
    _log_event("brief_generation_started", date=date_str)
    warnings: list[str] = []
    fallback_used = False
    llm_model: str | None = None
    token_usage = 0

    logger.info("Step 1: 获取市场数据...")
    snapshot = await get_market_snapshot()
    snapshot_dict = snapshot.model_dump()
    if snapshot.error:
        warnings.append(f"市场数据存在缺口: {snapshot.error}")
        _log_event(
            "brief_market_snapshot_warning",
            date=date_str,
            error=snapshot.error,
            indices=len(snapshot.indices),
            hot_sectors=len(snapshot.hot_sectors),
            total_count=snapshot.stats.total_count,
        )
    else:
        _log_event(
            "brief_market_snapshot_ready",
            date=date_str,
            indices=len(snapshot.indices),
            hot_sectors=len(snapshot.hot_sectors),
            total_count=snapshot.stats.total_count,
        )

    logger.info("Step 2: 获取新闻数据...")
    news_items = await get_market_news()
    _log_event("brief_news_ready", date=date_str, count=len(news_items))

    brief_content: MarketBriefContent
    if _has_market_context(snapshot_dict):
        logger.info("Step 3: 构建 LLM prompt...")
        market_text = format_snapshot_for_prompt(snapshot)
        news_text = format_news_for_prompt(news_items)
        user_prompt = build_brief_prompt(market_text, news_text)

        logger.info("Step 4: 调用 LLM 生成简报...")
        llm_result = await call_llm(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
            expect_json=True,
            temperature=0.7,
        )
        llm_model = llm_result.model or llm_model
        token_usage = llm_result.total_tokens or token_usage

        if llm_result.success:
            logger.info("Step 5: 校验 LLM 输出并注入结构化字段...")
            try:
                brief_content = MarketBriefContent(
                    **normalize_brief_content(
                        llm_result.parsed_json,
                        market_data=snapshot_dict,
                        news_items=news_items,
                    )
                )
                _log_event(
                    "brief_generation_llm_success",
                    date=date_str,
                    model=llm_model,
                    token_usage=token_usage,
                )
            except Exception as e:
                fallback_used = True
                warnings.append(f"LLM 输出结构异常，已改用模板化 fallback: {e}")
                logger.error(f"LLM 输出结构校验失败: {e}", exc_info=True)
                brief_content = _build_template_brief_content(snapshot, news_items)
                _log_event(
                    "brief_generation_fallback",
                    date=date_str,
                    reason="llm_validation_failed",
                    error=str(e),
                )
        else:
            fallback_used = True
            warnings.append(f"LLM 生成失败，已改用模板化 fallback: {llm_result.error}")
            brief_content = _build_template_brief_content(snapshot, news_items)
            _log_event(
                "brief_generation_fallback",
                date=date_str,
                reason="llm_failed",
                error=llm_result.error,
            )
    else:
        fallback_used = True
        warnings.append(
            f"市场数据不足，已直接使用模板化 fallback: {snapshot.error or '未获取到足够行情数据'}"
        )
        brief_content = _build_template_brief_content(snapshot, news_items)
        _log_event(
            "brief_generation_fallback",
            date=date_str,
            reason="market_data_insufficient",
            error=snapshot.error,
        )

    logger.info("Step 6: 存入数据库...")
    try:
        await _save_brief_to_db(
            target_date=target_date,
            snapshot=snapshot,
            brief_content=brief_content,
            llm_model=llm_result.model,
            token_usage=llm_result.total_tokens,
        )
    except Exception as e:
        logger.error(f"简报保存失败: {e}", exc_info=True)
        return BriefGenerateResult(
            success=True,
            date=date_str,
            brief=brief_content,
            llm_model=llm_model,
            token_usage=token_usage,
            fallback_used=fallback_used,
            error=f"简报已生成但保存失败: {e}",
        )

    _log_event(
        "brief_generation_completed",
        date=date_str,
        status="success",
        fallback_used=fallback_used,
        model=llm_model,
        token_usage=token_usage,
    )
    return BriefGenerateResult(
        success=True,
        date=date_str,
        brief=brief_content,
        llm_model=llm_model,
        token_usage=token_usage,
        fallback_used=fallback_used,
        error="；".join(warnings) if warnings else None,
    )


async def _save_brief_to_db(
    target_date: date,
    snapshot: MarketSnapshot,
    brief_content: MarketBriefContent,
    llm_model: str,
    token_usage: int,
) -> None:
    """保存简报到数据库（upsert）"""
    async with async_session_factory() as session:
        stmt = select(MarketBrief).where(MarketBrief.date == target_date)
        result = await session.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing:
            existing.market_data = snapshot.model_dump_json()
            existing.brief_content = brief_content.model_dump_json()
            existing.llm_model = llm_model
            existing.token_usage = token_usage
            existing.created_at = datetime.now(timezone.utc)
            logger.info(f"更新已有简报: {target_date}")
        else:
            session.add(MarketBrief(
                date=target_date,
                market_data=snapshot.model_dump_json(),
                brief_content=brief_content.model_dump_json(),
                llm_model=llm_model,
                token_usage=token_usage,
            ))
            logger.info(f"创建新简报: {target_date}")

        await session.commit()


async def get_brief_by_date(
    target_date: date,
    db: AsyncSession,
) -> dict | None:
    """从数据库获取指定日期的简报，并统一升级到最终结构。"""
    stmt = select(MarketBrief).where(MarketBrief.date == target_date)
    result = await db.execute(stmt)
    record = result.scalar_one_or_none()

    if not record:
        return None

    market_data = _load_json_payload(record.market_data) if record.market_data else None
    brief_content = normalize_brief_content(
        _load_json_payload(record.brief_content),
        market_data=market_data,
    )

    return {
        "id": record.id,
        "date": record.date.isoformat(),
        "brief_content": brief_content,
        "market_data": market_data,
        "llm_model": record.llm_model,
        "token_usage": record.token_usage,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


async def get_brief_list(
    db: AsyncSession,
    limit: int = 30,
    offset: int = 0,
) -> dict:
    """获取简报列表（按日期倒序）"""
    from sqlalchemy import func

    count_stmt = select(func.count(MarketBrief.id))
    count_result = await db.execute(count_stmt)
    total = count_result.scalar() or 0

    stmt = (
        select(MarketBrief)
        .order_by(MarketBrief.date.desc())
        .offset(offset)
        .limit(limit)
    )
    result = await db.execute(stmt)
    records = result.scalars().all()

    items = []
    for record in records:
        market_data = _load_json_payload(record.market_data) if record.market_data else None
        brief_data = normalize_brief_content(
            _load_json_payload(record.brief_content),
            market_data=market_data,
        )
        brief_version = brief_data["brief_version"]
        items.append({
            "id": record.id,
            "date": record.date.isoformat(),
            "headline": brief_version.get("headline", ""),
            "sentiment": brief_version.get("sentiment_label", ""),
            "llm_model": record.llm_model,
            "created_at": record.created_at.isoformat() if record.created_at else None,
        })

    return {"total": total, "items": items}
