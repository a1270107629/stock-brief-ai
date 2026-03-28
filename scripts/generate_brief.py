#!/usr/bin/env python3
"""
scripts/generate_brief.py
手动生成每日市场简报的独立脚本

用法:
    python -m scripts.generate_brief
    python -m scripts.generate_brief --date 2024-01-15

注意: 需要在项目根目录运行，且 .env 已配置 LLM_API_KEY
"""

import asyncio
import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

# 将项目根目录加入 sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def main(target_date: date | None = None):
    """主函数"""
    # 导入放在函数内，确保 sys.path 已设置
    from app.db.session import init_db, close_db
    from app.services.brief_service import generate_daily_brief

    # 初始化数据库
    await init_db()

    try:
        print(f"\n{'='*50}")
        print(f"📋 StockBriefAI - 手动生成简报")
        print(f"{'='*50}")
        print(f"目标日期: {target_date or date.today()}")
        print(f"开始时间: {datetime.now().strftime('%H:%M:%S')}")
        print(f"{'='*50}\n")

        result = await generate_daily_brief(target_date)

        print(f"\n{'='*50}")
        if result.success:
            print("✅ 简报生成成功!")
            print(f"日期: {result.date}")
            print(f"模型: {result.llm_model}")
            print(f"Tokens: {result.token_usage}")
            if result.brief:
                bv = result.brief.brief_version
                dv = result.brief.detail_version
                print(f"\n🌡️ 温度: {bv.market_temperature}")
                print(f"📝 标题: {bv.headline}")
                print(f"🎯 情绪: {bv.sentiment_label}")
                print(f"🏷️ 风格: {bv.style}")
                print(f"🔎 摘要: {bv.summary_line}")
                print(f"\n📌 主线: {dv.main_line_summary}")
                print(f"\n🔑 关键观察:")
                for i, obs in enumerate(dv.key_observations, 1):
                    print(f"  {i}. [{obs.title}] {obs.detail}")
                print(f"\n⚠️ 风险观察:")
                for i, risk in enumerate(dv.risk_watch, 1):
                    print(f"  {i}. [{risk.title}] {risk.market_impact}")
                if dv.must_read_news:
                    print(f"\n📰 必读新闻:")
                    for n in dv.must_read_news:
                        print(f"  [{n.category}] {n.title} — {n.impact}")
            if result.error:
                print(f"\n⚠️ 警告: {result.error}")
        else:
            print("❌ 简报生成失败!")
            print(f"错误: {result.error}")

        print(f"{'='*50}\n")

    finally:
        await close_db()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="手动生成每日市场简报")
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="目标日期 (YYYY-MM-DD)，默认为今天",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="开启调试日志",
    )
    args = parser.parse_args()

    # 配置日志
    log_level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # 降低第三方库日志级别
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)

    target = None
    if args.date:
        target = date.fromisoformat(args.date)

    asyncio.run(main(target))
