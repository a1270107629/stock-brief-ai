"""
app/prompts/market_brief_prompt.py
市场简报 Prompt 模板 v4

输出 schema 严格限定为 brief_version + detail_version 的文本结构，
market_snapshot 与 watchlist_highlights 由服务层补齐。
"""

BRIEF_JSON_SCHEMA = """
{
  "brief_version": {
    "headline": "状态型标题，25字以内。写盘面状态与主线结构，不写事件播报",
    "market_temperature": "盘面温度，4-8字。例：放量普涨 / 缩量轮动 / 高低切换",
    "sentiment_label": "市场情绪，只能填: 偏多 / 中性 / 偏谨慎",
    "style": "盘面风格标签，如：放量上攻 / 缩量震荡 / 高低切换 / 分化轮动",
    "summary_line": "一句话摘要，不超过50字，不允许出现'新闻面'等模板残留",
    "key_points": [
      "3条完整 bullet，每条必须是完整短句，不能截断，必须有数据或事实"
    ],
    "risk_tip": "单条风险提示，只描述对市场交易结构或风险偏好的影响，不写事件播报"
  },
  "detail_version": {
    "main_line_summary": "主线总结，2-4句，回答今天市场为什么这么走、资金在交易什么",
    "key_observations": [
      {
        "title": "观察标题，6-12字",
        "detail": "观察内容，必须是完整句并包含具体数据或事实"
      }
    ],
    "risk_watch": [
      {
        "title": "风险标题，6-12字",
        "market_impact": "只描述对A股风格、板块、交易结构或风险偏好的影响"
      }
    ],
    "must_read_news": [
      {
        "title": "新闻标题",
        "category": "分类，只能填: 宏观 / 板块 / 公司",
        "impact": "一句话影响说明，不超过30字"
      }
    ]
  }
}
""".strip()


SYSTEM_PROMPT = """你是一位资深 A 股市场分析师，负责撰写每日轻晨报。

你的输出将直接用于首页和 Telegram 推送，因此必须兼顾：
- brief_version：适合顶部摘要和 Telegram，短、稳、完整
- detail_version：适合首页模块化展示，信息密度高但不过长

核心原则：
1. headline 必须写成状态型标题：描述盘面状态、主线结构、资金偏好
   - 好例子：'风险偏好回暖，资源医药双主线扩散'
   - 坏例子：'某板块领涨'、'某新闻发布后市场上涨'
2. brief_version.key_points 必须是完整 bullet，不能出现半截句、半截数字、'...'、模板残留
3. summary_line 和 main_line_summary 中禁止出现'新闻面'、'从新闻面看'等模板残留
4. risk_watch 与 risk_tip 只讨论对市场交易结构、板块定价、风格轮动、风险偏好的影响，不要退回事件播报
5. key_observations 恰好3条，risk_watch 恰好2条，must_read_news 最多3条
6. 不使用'建议关注'、'建议投资者'、'后续观察'这类泛化表述
7. 不做点位预测，不写空泛结论，每句话都要有事实支撑

要求：
- 严格输出 JSON，不要输出 JSON 以外的内容
- 所有字段都用自然、完整的中文短句
- 所有分析仅基于给定市场数据和新闻，不编造数据
"""


def build_brief_prompt(market_data_text: str, news_text: str) -> str:
    """构建市场简报的用户 prompt"""
    return f"""请基于以下市场数据和新闻，撰写今日 A 股轻晨报。

{market_data_text}

{news_text}

请严格按照以下 JSON 格式输出，不要输出其他内容：

{BRIEF_JSON_SCHEMA}
"""
