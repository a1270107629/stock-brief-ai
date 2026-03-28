#!/usr/bin/env python3
"""
scripts/run_daily_job.py
手动执行完整每日任务

包含：生成市场简报 → 个股分析 → Telegram 推送

用法:
    python -m scripts.run_daily_job
    python -m scripts.run_daily_job --debug
"""

import asyncio
import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def main():
    from app.db.session import init_db, close_db
    from app.services.daily_job_service import run_daily_job

    await init_db()

    try:
        print(f"\n{'='*50}")
        print(f"📊 StockBriefAI - 每日任务")
        print(f"{'='*50}")
        print(f"日期: {date.today()}")
        print(f"开始: {datetime.now().strftime('%H:%M:%S')}")
        print(f"{'='*50}\n")

        result = await run_daily_job()

        print(f"\n{'='*50}")
        print(f"📋 任务结果")
        print(f"{'='*50}")
        print(f"状态: {result['status']}")
        print(f"简报: {'✅' if result['brief_ok'] else '❌'}")
        print(f"个股: {result['stocks_success']}/{result['stocks_total']} 成功")
        print(f"推送: {'✅' if result['push_ok'] else '❌ (未配置或发送失败)'}")
        print(f"{'='*50}\n")

    finally:
        await close_db()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="手动执行完整每日任务")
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

    asyncio.run(main())
