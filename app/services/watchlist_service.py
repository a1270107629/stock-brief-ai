"""
app/services/watchlist_service.py
自选股列表管理

功能：
- CRUD 操作
- symbol 清洗（纯数字、6位补零）
- 去重检查
- 数量上限（默认 20）
"""

from __future__ import annotations

import logging
import re

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Watchlist

logger = logging.getLogger(__name__)

MAX_WATCHLIST_SIZE = 20


def clean_stock_code(code: str) -> str:
    """
    清洗股票代码：
    - 去除空格和前后缀
    - 移除 SH/SZ/sh/sz 等交易所前缀
    - 确保 6 位数字，左补零
    """
    code = code.strip()
    # 移除 sh/sz/SH/SZ. 前缀
    code = re.sub(r'^(sh|sz|SH|SZ|\.)', '', code)
    # 只保留数字
    code = re.sub(r'[^0-9]', '', code)
    # 补零到 6 位
    if len(code) < 6:
        code = code.zfill(6)
    return code[:6]


async def get_watchlist(db: AsyncSession) -> list[dict]:
    """获取所有自选股"""
    stmt = select(Watchlist).where(Watchlist.is_active == True).order_by(Watchlist.created_at)
    result = await db.execute(stmt)
    items = result.scalars().all()
    return [
        {
            "id": w.id,
            "stock_code": w.stock_code,
            "stock_name": w.stock_name or "",
            "notes": w.notes or "",
            "is_active": w.is_active,
            "created_at": w.created_at.isoformat() if w.created_at else None,
        }
        for w in items
    ]


async def get_active_codes(db: AsyncSession) -> list[str]:
    """获取所有启用的自选股代码"""
    stmt = select(Watchlist.stock_code).where(Watchlist.is_active == True)
    result = await db.execute(stmt)
    return [row[0] for row in result.all()]


async def add_stock(
    db: AsyncSession,
    stock_code: str,
    stock_name: str = "",
    notes: str = "",
) -> dict:
    """
    添加自选股

    Returns:
        {"success": bool, "message": str, ...}
    """
    code = clean_stock_code(stock_code)
    if not code or len(code) != 6:
        return {"success": False, "message": f"无效的股票代码: {stock_code}"}

    # 检查数量限制
    count_stmt = select(func.count(Watchlist.id)).where(Watchlist.is_active == True)
    count_result = await db.execute(count_stmt)
    current_count = count_result.scalar() or 0
    if current_count >= MAX_WATCHLIST_SIZE:
        return {
            "success": False,
            "message": f"自选股数量已达上限 {MAX_WATCHLIST_SIZE} 只",
        }

    # 检查去重
    existing_stmt = select(Watchlist).where(Watchlist.stock_code == code)
    existing_result = await db.execute(existing_stmt)
    existing = existing_result.scalar_one_or_none()

    if existing:
        if existing.is_active:
            return {"success": False, "message": f"{code} 已在自选股中"}
        # 重新激活
        existing.is_active = True
        existing.stock_name = stock_name or existing.stock_name
        existing.notes = notes or existing.notes
        await db.flush()
        return {"success": True, "message": f"已重新添加 {code}", "stock_code": code}

    w = Watchlist(
        stock_code=code,
        stock_name=stock_name,
        notes=notes,
        is_active=True,
    )
    db.add(w)
    await db.flush()
    logger.info(f"添加自选股: {code} {stock_name}")
    return {"success": True, "message": f"已添加 {code}", "stock_code": code}


async def remove_stock(db: AsyncSession, stock_code: str) -> dict:
    """删除自选股（软删除，设为 inactive）"""
    code = clean_stock_code(stock_code)
    stmt = select(Watchlist).where(Watchlist.stock_code == code)
    result = await db.execute(stmt)
    w = result.scalar_one_or_none()

    if not w:
        return {"success": False, "message": f"未找到 {code}"}

    w.is_active = False
    await db.flush()
    logger.info(f"删除自选股: {code}")
    return {"success": True, "message": f"已删除 {code}"}


async def batch_set_watchlist(
    db: AsyncSession,
    codes: list[str],
) -> dict:
    """
    批量设置自选股列表（替换模式）

    会清除当前所有自选，设置为新的列表
    """
    # 清洗去重
    cleaned = list(dict.fromkeys(clean_stock_code(c) for c in codes if c.strip()))
    if len(cleaned) > MAX_WATCHLIST_SIZE:
        cleaned = cleaned[:MAX_WATCHLIST_SIZE]

    # 先把所有现有的设为 inactive
    all_stmt = select(Watchlist)
    all_result = await db.execute(all_stmt)
    for w in all_result.scalars().all():
        w.is_active = False

    # 逐个添加或重新激活
    added = []
    for code in cleaned:
        existing_stmt = select(Watchlist).where(Watchlist.stock_code == code)
        existing_result = await db.execute(existing_stmt)
        existing = existing_result.scalar_one_or_none()

        if existing:
            existing.is_active = True
        else:
            db.add(Watchlist(stock_code=code, is_active=True))
        added.append(code)

    await db.flush()
    logger.info(f"批量设置自选股: {added}")
    return {
        "success": True,
        "message": f"已设置 {len(added)} 只自选股",
        "codes": added,
    }
