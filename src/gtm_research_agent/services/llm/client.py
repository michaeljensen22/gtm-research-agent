from dataclasses import dataclass
from typing import Any

from openai import APIError, APITimeoutError, OpenAI

from gtm_research_agent.core.config import (
    LLM_PROVIDER_META,
    LLM_PROVIDER_OPENAI,
    Settings,
)
from gtm_research_agent.core.exceptions import LLMConfigurationError, LLMError
from gtm_research_agent.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class LLMCompletionResult:
    content: str
    model: str


def complete_chat(
    messages: list[dict[str, str]],
    *,
    settings: Settings | None = None,
    client: OpenAI | None = None,
) -> LLMCompletionResult:
    """Send a chat completion request to the configured LLM provider."""
    settings = settings or Settings()
    _ensure_api_key_configured(settings)

    owned_client = client is None
    openai_client = client or build_llm_client(settings)

    try:
        response = openai_client.chat.completions.create(
            model=settings.llm_model,
            messages=messages,
        )
    except APITimeoutError as exc:
        raise LLMError("LLM request timed out") from exc
    except APIError as exc:
        raise LLMError(f"LLM request failed: {exc}") from exc
    finally:
        if owned_client:
            openai_client.close()

    content = _extract_message_content(response)
    logger.info(
        "llm completion succeeded",
        extra={
            "event": "llm_completion_succeeded",
            "model": settings.llm_model,
            "provider": settings.llm_provider,
        },
    )
    return LLMCompletionResult(content=content, model=settings.llm_model)


def build_llm_client(settings: Settings) -> OpenAI:
    """Create an OpenAI SDK client for the configured LLM provider."""
    provider = settings.llm_provider.lower()
    if provider == LLM_PROVIDER_META:
        return OpenAI(
            base_url=settings.meta_model_api_base_url,
            api_key=settings.meta_model_api_key,
            timeout=settings.llm_timeout_seconds,
        )
    if provider == LLM_PROVIDER_OPENAI:
        return OpenAI(
            api_key=settings.openai_api_key,
            timeout=settings.llm_timeout_seconds,
        )
    raise LLMConfigurationError(f"Unsupported LLM_PROVIDER: {settings.llm_provider}")


def _ensure_api_key_configured(settings: Settings) -> None:
    provider = settings.llm_provider.lower()
    if provider not in {LLM_PROVIDER_META, LLM_PROVIDER_OPENAI}:
        raise LLMConfigurationError(f"Unsupported LLM_PROVIDER: {settings.llm_provider}")
    if not settings.is_llm_configured():
        raise LLMConfigurationError(f"{settings.llm_api_key_env_var()} is not configured")


def _extract_message_content(response: Any) -> str:
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError) as exc:
        raise LLMError("LLM response did not include message content") from exc

    if not content:
        raise LLMError("LLM response was empty")

    return content
