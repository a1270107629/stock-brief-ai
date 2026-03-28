#!/usr/bin/env python3
"""
scripts/generate_stock_analysis.py
手动生成自选股分析

用法:
    # 分析自选股列表中的所有股票
    python -m scripts.generate_stock_analysis

    # 分析指定股票
    python -m scripts.generate_stock_analysis --codes 000001,600519,300750

    # 设置自选股并分析
    python -m scripts.generate_stock_analysis --set-watchlist 000001,600519,300750
"""

import asyncio
import argparse
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def main(
    codes: list[str] | None = None,
    set_watchlist: list[str] | None = None,
):
    from app.db.session import init_db, close_db, async_session_factory
    from app.services.stock_analysis_service import analyze_watchlist
    from app.services.watchlist_service import get_active_codes, batch_set_watchlist
    from app.schemas.stock import STANCE_LABELS

    await init_db()

    try:
        async with async_session_factory() as db:
            # 如果指定了 --set-watchlist，先设置自选股
            if set_watchlist:
                result = await batch_set_watchlist(db, set_watchlist)
                await db.commit()
                print(f"✅ {result['message']}: {result.get('codes', [])}")

            # 确定要分析的股票列表
            if codes:
                stock_codes = codes
            else:
                stock_codes = await get_active_codes(db)

        if not stock_codes:
            print("❌ 没有自选股。请先添加自选股或使用 --codes 指定。")
            print("   示例: python -m scripts.generate_stock_analysis --codes 000001,600519")
            return

        print(f"\n{'='*50}")
        print(f"📊 StockBriefAI - 个股分析")
        print(f"{'='*50}")
        print(f"日期: {date.today()}")
        print(f"股票: {', '.join(stock_codes)}")
        print(f"{'='*50}\n")

        results = await analyze_watchlist(stock_codes)

        print(f"\n{'='*50}")
        print(f"📋 分析结果")
        print(f"{'='*50}\n")

        for r in results:
            if r.success and r.analysis:
                stance_cn = STANCE_LABELS.get(r.analysis.stance, "观察")
                print(f"✅ {r.stock_code}({r.stock_name}) - {stance_cn}")
                print(f"   {r.analysis.summary}")
                print(f"   观点: {r.analysis.core_view}")
                if r.analysis.relation_to_market:
                    print(f"   市场关联: {r.analysis.relation_to_market}")
                print(f"   看多: {', '.join(r.analysis.bullish_factors)}")
                print(f"   风险: {', '.join(r.analysis.risk_factors)}")
                print(f"   关注: {', '.join(r.analysis.watch_points)}")
                if r.token_usage:
                    print(f"   Tokens: {r.token_usage}")
            else:
                print(f"❌ {r.stock_code} - 分析失败: {r.error}")
            print()

        success = sum(1 for r in results if r.success)
        print(f"总计: {success}/{len(results)} 成功")
        print(f"{'='*50}\n")

    finally:
        await close_db()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="手动生成个股分析")
    parser.add_argument(
        "--codes", type=str, default=None,
        help="股票代码，逗号分隔，如 000001,600519,300750",
    )
    parser.add_argument(
        "--set-watchlist", type=str, default=None,
        help="设置自选股并分析，逗号分隔",
    )
    parser.add_argument("--debug", action="store_true", help="开启调试日志")
    args = parser.parse_args()

    log_level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)

    codes = args.codes.split(",") if args.codes else None
    set_wl = args.set_watchlist.split(",") if args.set_watchlist else None

    asyncio.run(main(codes=codes, set_watchlist=set_wl))
