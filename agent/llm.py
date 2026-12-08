"""Shared DeepSeek chat model for every agent and structured-output retry."""
from langchain_openai import ChatOpenAI

from config.settings import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    LLM_MODEL,
    LLM_TEMPERATURE,
)


def create_chat_model(model: str | None = None, *, temperature: float = LLM_TEMPERATURE,
                      timeout: float = 120) -> ChatOpenAI:
    if not DEEPSEEK_API_KEY:
        raise ValueError("DEEPSEEK_API_KEY is required; use the local startup script or set it in the environment")
    return ChatOpenAI(
        model=model or LLM_MODEL,
        api_key=DEEPSEEK_API_KEY,
        base_url=DEEPSEEK_BASE_URL,
        temperature=temperature,
        timeout=timeout,
        max_retries=2,
        # Existing agent messages do not preserve reasoning_content across tool calls.
        extra_body={"thinking": {"type": "disabled"}},
    )
