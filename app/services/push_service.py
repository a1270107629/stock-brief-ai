"""
app/services/push_service.py
Telegram 推送服务

特性：
- 封装 Telegram Bot API 发送
- 推送失败不影响主任务
- 配置为空时静默跳过
- 支持长文本自动截断（Telegram 限制 4096 字符）
"""

from __future__ import annotations

import logging

import httpx

from app.core.config import settings
from app.schemas.stock import STANCE_LABELS, STANCE_META
from app.services.brief_service import sort_watchlist_highlights

logger = logging.getLogger(__name__)

MAX_TELEGRAM_LENGTH = 4096


def _ensure_sentence(text: str | None, fallback: str = "") -> str:
    cleaned = str(text or fallback).strip()
    if not cleaned:
        return ""
    cleaned = cleaned.rstrip()
    if cleaned.endswith("..."):
        cleaned = cleaned[:-3].rstrip()
    if cleaned and cleaned[-1] not in "。！？!?":
        cleaned += "。"
    return cleaned


def _truncate_telegram_text(text: str) -> str:
    """按完整行裁切，避免半截句。"""
    if len(text) <= MAX_TELEGRAM_LENGTH:
        return text

    tail = "\n\n...(内容已截断)"
    lines = text.splitlines()
    kept: list[str] = []
    current_length = 0

    for line in lines:
        candidate_length = current_length + len(line) + (1 if kept else 0)
        if candidate_length + len(tail) > MAX_TELEGRAM_LENGTH:
            break
        kept.append(line)
        current_length = candidate_length

    if not kept:
        return text[: MAX_TELEGRAM_LENGTH - len(tail)] + tail
    return "\n".join(kept) + tail


def _build_watchlist_highlights_from_results(stock_results: list, limit: int = 3) -> list[dict]:
    """把个股分析结果映射为 brief_version 使用的简短卡片。"""
    highlights = []
    for result in stock_results:
        if not result.success or not result.analysis:
            continue
        watch_points = result.analysis.watch_points or []
        highlights.append({
            "stock_code": result.stock_code,
            "stock_name": result.stock_name,
            "stance": result.analysis.stance,
            "stance_label": STANCE_LABELS.get(result.analysis.stance, "观察"),
            "summary": _ensure_sentence(result.analysis.summary, "短线暂以跟踪为主"),
            "core_view": _ensure_sentence(result.analysis.core_view, "当前缺少足够信息形成更明确判断"),
            "relation_to_market": _ensure_sentence(
                result.analysis.relation_to_market,
                "与今日主线的直接联动暂不明显，更多取决于自身催化和资金承接",
            ),
            "price": result.quote.price if result.quote else None,
            "change_pct": result.quote.change_pct if result.quote else None,
            "watch_point": _ensure_sentence(
                watch_points[0] if watch_points else "",
                "后续重点看量价与催化是否继续共振",
            ),
        })
    return sort_watchlist_highlights(highlights)[:limit]


async def send_telegram(text: str) -> bool:
    """
    发送文本消息到 Telegram

    Returns:
        True 成功，False 失败（不抛异常）
    """
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        logger.info("Telegram 未配置，跳过推送")
        return False

    text = _truncate_telegram_text(text)

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    body = {
        "chat_id": settings.telegram_chat_id,
        "text": text,
    }

    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, json=body)

            data = resp.json()
            if data.get("ok"):
                logger.info(f"Telegram 推送成功, message_id={data['result']['message_id']}")
                return True
            logger.error(f"Telegram 推送失败: {data}")
            return False

        except Exception as e:
            logger.warning(f"Telegram 推送异常 (attempt {attempt + 1}): {e}")
            if attempt == 0:
                import asyncio
                await asyncio.sleep(2)

    return False


def format_unified_brief(brief_result, stock_results: list, date_str: str) -> str:
    """
    生成统一的 Telegram 摘要版晨报。

    规则：
    - 只消费 brief_version
    - 不对 summary_line / bullet 做粗暴截断
    - 自选股按主线相关度 + 当日辨识度排序
    """
    if not brief_result.success or not brief_result.brief:
        return f"📊 {date_str} 市场晨报生成失败\n\n原因: {brief_result.error}"

    brief_version = brief_result.brief.brief_version
    watchlist_highlights = (
        [
            item.model_dump() if hasattr(item, "model_dump") else item
            for item in brief_version.watchlist_highlights
        ]
        or _build_watchlist_highlights_from_results(stock_results)
    )

    lines = [
        f"📊 A股晨报 ({date_str})",
        "",
        f"📝 {brief_version.headline or '市场延续震荡，主线仍待确认'}",
        f"🌡️ {brief_version.market_temperature or '震荡整理'} · {brief_version.sentiment_label or '中性'}",
    ]
    if brief_version.style:
        lines.append(f"🏷️ {brief_version.style}")
    if brief_version.summary_line:
        lines.append(f"📌 {_ensure_sentence(brief_version.summary_line, '今日盘面以现有数据所示结构为准')}")

    if brief_version.key_points:
        lines.append("")
        lines.append("🔑 重点:")
        for point in brief_version.key_points[:3]:
            lines.append(f"  • {_ensure_sentence(point)}")

    if watchlist_highlights:
        lines.append("")
        lines.append("⭐ 自选股:")
        for item in watchlist_highlights[:3]:
            stance = item.get("stance") or "watch"
            meta = STANCE_META.get(stance, STANCE_META["watch"])
            stock_name = item.get("stock_name") or item.get("stock_code") or "未命名标的"
            summary = _ensure_sentence(item.get("summary"), "短线暂以跟踪为主")
            lines.append(f"  {meta['emoji']} {meta['label']} | {stock_name} {summary}")

    if brief_version.risk_tip:
        lines.append("")
        lines.append(f"⚠️ {_ensure_sentence(brief_version.risk_tip)}")

    return "\n".join(lines)
