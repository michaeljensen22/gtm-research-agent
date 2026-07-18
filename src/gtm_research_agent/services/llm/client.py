import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    BadRequestError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from gtm_research_agent.core.config import (
    LLM_PROVIDER_META,
    LLM_PROVIDER_OPENAI,
    Settings,
)
from gtm_research_agent.core.exceptions import LLMConfigurationError, LLMError
from gtm_research_agent.core.logging import get_logger

logger = get_logger(__name__)

STOP_REASON_COMPLETED = "completed"
STOP_REASON_MODEL_STOPPED = "model_stopped"
STOP_REASON_MAX_ITERATIONS = "max_iterations"

# Corrective message injected when the model ends its turn in plain text without
# calling the completion tool. Nudges it back onto the tool-calling path.
_SUBMIT_NUDGE_MESSAGE = (
    "You have not called submit_report yet. You MUST call the submit_report tool "
    "exactly once now to finish; do not reply in plain text."
)

# Provider failures worth retrying: timeouts, dropped connections, rate limits,
# and 5xx server errors are transient. Auth/config/bad-request errors are not.
_TRANSIENT_EXCEPTIONS = (
    APITimeoutError,
    APIConnectionError,
    RateLimitError,
    InternalServerError,
)

# Optional injection point so tests can run retries without real backoff sleeps.
SleepFn = Callable[[float], None]


@dataclass(frozen=True)
class LLMCompletionResult:
    content: str
    model: str


@dataclass(frozen=True)
class AgenticResult:
    """Outcome of an agentic tool-call loop."""

    iterations: int
    tool_calls: int
    stop_reason: str
    model: str


def complete_chat(
    messages: list[dict[str, str]],
    *,
    settings: Settings | None = None,
    client: OpenAI | None = None,
    response_format: dict[str, Any] | None = None,
    sleep: SleepFn | None = None,
) -> LLMCompletionResult:
    """Send a chat completion request to the configured LLM provider.

    Transient provider failures are retried with bounded backoff. When
    ``response_format`` is supplied (provider JSON-schema mode) but the provider
    rejects it, the request is retried once without it so callers can still fall
    back to text parsing — a provider that ignores structured output must not
    break analysis.
    """
    settings = settings or Settings()
    _ensure_api_key_configured(settings)

    owned_client = client is None
    openai_client = client or build_llm_client(settings)

    try:
        response = _create_chat_completion(
            openai_client,
            settings=settings,
            messages=messages,
            response_format=response_format,
            sleep=sleep,
        )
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


def _create_chat_completion(
    client: OpenAI,
    *,
    settings: Settings,
    messages: list[dict[str, Any]],
    response_format: dict[str, Any] | None,
    sleep: SleepFn | None,
) -> Any:
    def request(*, use_structured: bool) -> Any:
        def operation() -> Any:
            kwargs: dict[str, Any] = {"model": settings.llm_model, "messages": messages}
            if use_structured and response_format is not None:
                kwargs["response_format"] = response_format
            return client.chat.completions.create(**kwargs)

        return _send_with_retries(operation, settings=settings, sleep=sleep)

    try:
        if response_format is None:
            return request(use_structured=False)
        try:
            return request(use_structured=True)
        except BadRequestError as exc:
            # Provider doesn't accept response_format — degrade gracefully to
            # plain text and let the caller's parser handle the raw JSON.
            logger.warning(
                "llm structured output unsupported; retrying without response_format",
                extra={
                    "event": "llm_structured_output_unsupported",
                    "model": settings.llm_model,
                    "provider": settings.llm_provider,
                    "error": str(exc),
                },
            )
            return request(use_structured=False)
    except APIError as exc:
        raise LLMError(f"LLM request failed: {exc}") from exc


def complete_agentic(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]],
    execute_tool: Callable[[str, dict[str, Any]], str],
    is_complete: Callable[[], bool],
    settings: Settings | None = None,
    client: OpenAI | None = None,
    max_iterations: int = 8,
    submit_nudge_retries: int = 0,
    sleep: SleepFn | None = None,
) -> AgenticResult:
    """Run a tool-calling loop until the agent completes, stops, or hits the cap.

    The caller owns the tools (`tools` schemas + `execute_tool` executor) and the
    completion signal (`is_complete`). This function only drives the loop: it sends
    the conversation to the model, dispatches any tool calls, appends results, and
    repeats. `messages` is mutated in place so callers can inspect the transcript.

    If the model ends its turn in plain text (no tool calls) while ``is_complete``
    is still False, it's nudged with a corrective user message to call the
    completion tool and the loop continues, up to ``submit_nudge_retries`` times.
    This budget is separate from ``max_iterations`` (nudge turns don't consume the
    tool-calling budget) so a stubborn model still can't loop forever. Once the
    nudges are exhausted the loop ends with ``STOP_REASON_MODEL_STOPPED``.
    """
    settings = settings or Settings()
    _ensure_api_key_configured(settings)

    owned_client = client is None
    openai_client = client or build_llm_client(settings)

    total_tool_calls = 0
    nudges_used = 0
    iteration = 0
    try:
        while iteration < max_iterations:
            iteration += 1
            try:
                response = _send_with_retries(
                    lambda: openai_client.chat.completions.create(
                        model=settings.llm_model,
                        messages=messages,
                        tools=tools,
                        tool_choice="auto",
                    ),
                    settings=settings,
                    sleep=sleep,
                )
            except APIError as exc:
                raise LLMError(f"LLM request failed: {exc}") from exc

            message = response.choices[0].message
            tool_calls = list(getattr(message, "tool_calls", None) or [])
            messages.append(_assistant_message_to_dict(message, tool_calls))

            if not tool_calls:
                if not is_complete() and nudges_used < submit_nudge_retries:
                    nudges_used += 1
                    # Nudge turns use their own budget, not the tool-calling one.
                    iteration -= 1
                    messages.append(
                        {"role": "user", "content": _SUBMIT_NUDGE_MESSAGE}
                    )
                    logger.info(
                        "agent submit nudge",
                        extra={
                            "event": "agentic_submit_nudge",
                            "attempt": nudges_used,
                            "iteration": iteration,
                        },
                    )
                    continue
                return AgenticResult(
                    iterations=iteration,
                    tool_calls=total_tool_calls,
                    stop_reason=STOP_REASON_MODEL_STOPPED,
                    model=settings.llm_model,
                )

            for tool_call in tool_calls:
                total_tool_calls += 1
                name = tool_call.function.name
                arguments = _parse_tool_arguments(tool_call.function.arguments)
                output = execute_tool(name, arguments)
                logger.info(
                    "agent tool call",
                    extra={
                        "event": "agent_tool_call",
                        "tool": name,
                        "iteration": iteration,
                    },
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": output,
                    }
                )

            if is_complete():
                return AgenticResult(
                    iterations=iteration,
                    tool_calls=total_tool_calls,
                    stop_reason=STOP_REASON_COMPLETED,
                    model=settings.llm_model,
                )

        return AgenticResult(
            iterations=max_iterations,
            tool_calls=total_tool_calls,
            stop_reason=STOP_REASON_MAX_ITERATIONS,
            model=settings.llm_model,
        )
    finally:
        if owned_client:
            openai_client.close()


def _assistant_message_to_dict(message: Any, tool_calls: list[Any]) -> dict[str, Any]:
    assistant: dict[str, Any] = {
        "role": "assistant",
        "content": getattr(message, "content", None) or "",
    }
    if tool_calls:
        assistant["tool_calls"] = [
            {
                "id": tool_call.id,
                "type": "function",
                "function": {
                    "name": tool_call.function.name,
                    "arguments": tool_call.function.arguments or "{}",
                },
            }
            for tool_call in tool_calls
        ]
    return assistant


def _parse_tool_arguments(raw_arguments: str | None) -> dict[str, Any]:
    if not raw_arguments:
        return {}
    try:
        parsed = json.loads(raw_arguments)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _send_with_retries(
    operation: Callable[[], Any],
    *,
    settings: Settings,
    sleep: SleepFn | None,
) -> Any:
    """Run a provider request, retrying transient failures with bounded backoff.

    Non-transient errors (auth, bad request, etc.) propagate immediately so the
    caller can translate them; exhausting the retry budget raises ``LLMError``.
    """
    sleep_fn = sleep if sleep is not None else time.sleep
    max_attempts = max(1, settings.llm_max_retries + 1)

    attempt = 0
    while True:
        attempt += 1
        try:
            return operation()
        except _TRANSIENT_EXCEPTIONS as exc:
            if attempt >= max_attempts:
                raise LLMError(_transient_failure_message(exc, attempt)) from exc
            backoff = settings.llm_retry_backoff_seconds * attempt
            logger.warning(
                "llm request failed transiently; retrying",
                extra={
                    "event": "llm_retry",
                    "attempt": attempt,
                    "model": settings.llm_model,
                    "provider": settings.llm_provider,
                    "error": str(exc),
                },
            )
            sleep_fn(backoff)


def _transient_failure_message(exc: Exception, attempts: int) -> str:
    base = "LLM request timed out" if isinstance(exc, APITimeoutError) else "LLM request failed"
    return f"{base} after {attempts} attempt(s): {exc}"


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
