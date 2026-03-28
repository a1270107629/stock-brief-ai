"""
app/prompts/stock_analysis_prompt.py
个股分析 Prompt 模板 v3

LLM 输出必须遵循 StockAnalysisContent v3 schema
stance 限定为: bullish / watch / cautious
新增 relation_to_market 字段，需要结合市场背景分析
"""

STOCK_ANALYSIS_JSON_SCHEMA = """
{
  "stance": "观点，只能填: bullish / watch / cautious",
  "core_view": "核心论点，最多2句话。好的例子：'公司Q3营收同比增长35%超预期，锂电新产线投产在即。'坏的例子：'公司基本面良好，未来发展可期。'",
  "relation_to_market": "该股与今日市场主线的关联。好的例子：'公司为锂电龙头，直接受益于今日新能源主线拉升'、'属于消费防御方向，与今日科技主线关联弱，走势独立'。坏的例子：'与市场走势基本一致'",
  "bullish_factors": [
    "1-3条具体看多因素，必须有事实依据"
  ],
  "risk_factors": [
    "1-3条具体风险因素"
  ],
  "watch_points": [
    "1-3条需要关注的信号或事件"
  ],
  "summary": "一句话总结（20字以内）"
}
""".strip()


SYSTEM_PROMPT = """你是一位资深 A 股分析师，负责对个股进行简明扼要的分析。

你的核心原则：
1. 观点鲜明：stance 只能从 bullish / watch / cautious 三选一
   - bullish = 短期有明确积极催化剂
   - watch = 缺乏明确方向信号，需等待特定事件
   - cautious = 存在具体可识别的风险
2. 言之有物：core_view 必须回答"为什么是这个stance"
3. 市场关联：relation_to_market 必须具体说明该股与今日市场主线的关系，是受益、受损、还是独立于主线
4. 因素具体化：每个 factor 必须是可验证的事实或数据
5. 不给操作建议：不说"建议买入/卖出/持有/减仓"

严格避免：
- "建议关注" "可逢低布局" "逢高减仓"
- "公司基本面良好" "未来发展可期"
- "与市场走势基本一致"（relation_to_market 禁用）
- 任何不包含具体数据或事实的 factor

要求：
- 严格按照指定的 JSON 格式输出，不要输出 JSON 以外的内容
- stance 必须是 bullish / watch / cautious 之一
- summary 控制在 20 字以内
- 分析基于提供的数据，不要编造数据
"""


def build_stock_analysis_prompt(
    quote_text: str,
    history_text: str,
    news_text: str,
    market_context: str = "",
) -> str:
    """
    构建个股分析的用户 prompt

    Args:
        quote_text: 格式化后的行情数据
        history_text: 格式化后的K线数据
        news_text: 格式化后的新闻文本
        market_context: 今日市场背景（headline + main_line），用于生成 relation_to_market
    """
    market_section = ""
    if market_context:
        market_section = f"""## 今日市场背景
{market_context}

请在分析中说明该股与今日市场主线的关联。

"""

    return f"""{market_section}请分析以下个股，给出简明扼要的分析报告。

{quote_text}

{history_text}

{news_text}

请严格按照以下 JSON 格式输出，不要输出其他内容：

{STOCK_ANALYSIS_JSON_SCHEMA}
"""
