"""
app/services/llm_service.py
LLM 调用服务 - 支持 OpenAI Responses API 和 Chat Completions API

特性：
- 优先使用 Responses API (/v1/responses)
- 回退到 Chat Completions API (/v1/chat/completions)
- 自动重试（最多 2 次）
- JSON 解析失败自动修复
- 超时控制
- token 用量跟踪
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    """LLM 调用结果"""
    success: bool
    content: str = ""
    parsed_json: dict | None = None
    model: str = ""
    total_tokens: int = 0
    error: str | None = None


def _extract_json(text: str) -> dict | None:
    """
    从 LLM 输出中提取 JSON

    处理常见情况：
    1. 纯 JSON
    2. 包裹在 ```json ... ``` 中
    3. 前后有多余文字
    """
    # 尝试直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 尝试提取 ```json ... ``` 块
    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # 尝试找到第一个 { 和最后一个 }
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass

    return None


def _extract_text_from_responses_api(data: dict) -> str:
    """从 Responses API 返回结构中提取文本"""
    output = data.get("output", [])
    parts = []
    for item in output:
        if item.get("type") == "message":
            for block in item.get("content", []):
                if block.get("type") == "output_text":
                    parts.append(block.get("text", ""))
    return "".join(parts)


def _extract_tokens_from_responses_api(data: dict) -> int:
    """从 Responses API 返回结构中提取 token 用量"""
    usage = data.get("usage", {})
    return usage.get("total_tokens", 0)


async def _call_responses_api(
    system_prompt: str,
    user_prompt: str,
    temperature: float,
) -> tuple[bool, str, int, str | None]:
    """
    调用 OpenAI Responses API (/v1/responses)

    Returns:
        (success, content, total_tokens, error)
    """
    base = settings.llm_base_url.rstrip("/")
    url = f"{base}/responses"

    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": settings.llm_model,
        "instructions": system_prompt,
        "input": user_prompt,
        "temperature": temperature,
        "max_output_tokens": 2000,
    }

    async with httpx.AsyncClient(timeout=90.0) as client:
        resp = await client.post(url, json=body, headers=headers)

    if resp.status_code != 200:
        error_text = resp.text[:300]
        return False, "", 0, f"Responses API HTTP {resp.status_code}: {error_text}"

    data = resp.json()

    # 检查 API 级别错误
    if data.get("error"):
        return False, "", 0, f"Responses API error: {data['error']}"

    content = _extract_text_from_responses_api(data)
    tokens = _extract_tokens_from_responses_api(data)

    return True, content, tokens, None


async def _call_chat_completions_api(
    system_prompt: str,
    user_prompt: str,
    temperature: float,
) -> tuple[bool, str, int, str | None]:
    """
    调用标准 Chat Completions API (/v1/chat/completions)
    作为 Responses API 的回退方案

    Returns:
        (success, content, total_tokens, error)
    """
    base = settings.llm_base_url.rstrip("/")
    url = f"{base}/chat/completions"

    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": 2000,
    }

    async with httpx.AsyncClient(timeout=90.0) as client:
        resp = await client.post(url, json=body, headers=headers)

    if resp.status_code != 200:
        error_text = resp.text[:300]
        return False, "", 0, f"Chat API HTTP {resp.status_code}: {error_text}"

    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        return False, "", 0, "Chat API 返回空 choices"

    content = choices[0].get("message", {}).get("content", "")
    tokens = data.get("usage", {}).get("total_tokens", 0)

    return True, content, tokens, None


async def call_llm(
    system_prompt: str,
    user_prompt: str,
    expect_json: bool = True,
    max_retries: int = 2,
    temperature: float = 0.7,
) -> LLMResponse:
    """
    调用 LLM API

    优先使用 Responses API，若不可用则回退到 Chat Completions API。

    Args:
        system_prompt: 系统提示词
        user_prompt: 用户提示词
        expect_json: 是否期望 JSON 输出
        max_retries: 最大重试次数
        temperature: 温度参数

    Returns:
        LLMResponse 包含结果或错误信息
    """
    if not settings.llm_api_key:
        return LLMResponse(
            success=False,
            error="LLM API Key 未配置，请在 .env 中设置 LLM_API_KEY",
        )

    last_error = None

    for attempt in range(max_retries + 1):
        try:
            logger.info(
                f"LLM 调用 (attempt {attempt + 1}/{max_retries + 1}) "
                f"model={settings.llm_model}"
            )

            # 优先 Responses API
            success, content, tokens, error = await _call_responses_api(
                system_prompt, user_prompt, temperature
            )

            # 如果 Responses API 404，回退到 Chat Completions
            if not success and error and "404" in error:
                logger.info("Responses API 不可用，回退到 Chat Completions API")
                success, content, tokens, error = await _call_chat_completions_api(
                    system_prompt, user_prompt, temperature
                )

            if not success:
                last_error = error
                logger.warning(f"LLM 调用失败 (attempt {attempt + 1}): {error}")
                continue

            logger.info(f"LLM 响应: {len(content)} chars, {tokens} tokens")

            # JSON 解析
            parsed = None
            if expect_json:
                parsed = _extract_json(content)
                if parsed is None:
                    if attempt < max_retries:
                        logger.warning(
                            f"JSON 解析失败 (attempt {attempt + 1})，将重试"
                        )
                        continue
                    return LLMResponse(
                        success=False,
                        content=content,
                        model=settings.llm_model,
                        total_tokens=tokens,
                        error=f"LLM 输出无法解析为 JSON: {content[:200]}...",
                    )

            return LLMResponse(
                success=True,
                content=content,
                parsed_json=parsed,
                model=settings.llm_model,
                total_tokens=tokens,
            )

        except httpx.TimeoutException:
            last_error = "LLM API 调用超时"
            logger.warning(f"LLM 超时 (attempt {attempt + 1})")
        except Exception as e:
            last_error = f"LLM 调用异常: {str(e)}"
            logger.error(f"LLM 调用异常: {e}", exc_info=True)

    return LLMResponse(success=False, error=last_error)
