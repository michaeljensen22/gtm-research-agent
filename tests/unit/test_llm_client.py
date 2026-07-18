from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from openai import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    APITimeoutError,
    RateLimitError,
)

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMConfigurationError, LLMError
from gtm_research_agent.services.llm.client import build_llm_client, complete_chat


def _content_response(content: str) -> SimpleNamespace:
    message = SimpleNamespace(content=content)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _SequenceCompletions:
    """Fake chat.completions.create that replays a scripted sequence.

    List items that are Exceptions are raised; anything else is returned. Each
    call's kwargs are recorded so tests can assert on params like response_format.
    """

    def __init__(self, items):
        self._items = list(items)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self._items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _SequenceClient:
    def __init__(self, items):
        self.chat = SimpleNamespace(completions=_SequenceCompletions(items))
        self.closed = False

    def close(self):
        self.closed = True


def _timeout() -> APITimeoutError:
    return APITimeoutError(httpx.Request("POST", "https://api.test/v1/chat/completions"))


def _connection_error() -> APIConnectionError:
    return APIConnectionError(request=httpx.Request("POST", "https://api.test/v1/chat/completions"))


def _status_exc(exc_type, status_code: int):
    request = httpx.Request("POST", "https://api.test/v1/chat/completions")
    response = httpx.Response(status_code, request=request)
    return exc_type("boom", response=response, body=None)


def test_complete_chat_raises_when_meta_api_key_missing():
    settings = Settings(llm_provider="meta", meta_model_api_key="")

    with pytest.raises(LLMConfigurationError, match="MODEL_API_KEY"):
        complete_chat([{"role": "user", "content": "Summarize Acme Corp."}], settings=settings)


def test_complete_chat_raises_when_openai_api_key_missing():
    settings = Settings(llm_provider="openai", openai_api_key="")

    with pytest.raises(LLMConfigurationError, match="OPENAI_API_KEY"):
        complete_chat([{"role": "user", "content": "Summarize Acme Corp."}], settings=settings)


def test_complete_chat_raises_for_unsupported_provider():
    settings = Settings(llm_provider="anthropic", meta_model_api_key="test-key")

    with pytest.raises(LLMConfigurationError, match="Unsupported LLM_PROVIDER"):
        complete_chat([{"role": "user", "content": "hello"}], settings=settings)


def test_build_llm_client_uses_meta_base_url_and_key():
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="meta-test-key",
        meta_model_api_base_url="https://api.meta.ai/v1",
        llm_timeout_seconds=45.0,
    )

    with patch("gtm_research_agent.services.llm.client.OpenAI") as mock_openai:
        build_llm_client(settings)

    mock_openai.assert_called_once_with(
        base_url="https://api.meta.ai/v1",
        api_key="meta-test-key",
        timeout=45.0,
    )


def test_build_llm_client_uses_openai_defaults():
    settings = Settings(
        llm_provider="openai",
        openai_api_key="openai-test-key",
        llm_timeout_seconds=30.0,
    )

    with patch("gtm_research_agent.services.llm.client.OpenAI") as mock_openai:
        build_llm_client(settings)

    mock_openai.assert_called_once_with(
        api_key="openai-test-key",
        timeout=30.0,
    )


def test_complete_chat_returns_assistant_message():
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_model="muse-spark-1.1",
    )
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content="Acme sells to enterprise teams."))]
    )

    result = complete_chat(
        [
            {"role": "system", "content": "You are a GTM analyst."},
            {"role": "user", "content": "Summarize Acme Corp."},
        ],
        settings=settings,
        client=mock_client,
    )

    assert result.content == "Acme sells to enterprise teams."
    assert result.model == "muse-spark-1.1"
    mock_client.chat.completions.create.assert_called_once_with(
        model="muse-spark-1.1",
        messages=[
            {"role": "system", "content": "You are a GTM analyst."},
            {"role": "user", "content": "Summarize Acme Corp."},
        ],
    )


def test_complete_chat_raises_llm_error_on_timeout():
    # Exhaust retries immediately with a no-op sleep so the test stays fast.
    settings = Settings(llm_provider="meta", meta_model_api_key="test-key", llm_max_retries=0)
    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = APITimeoutError(MagicMock())

    with pytest.raises(LLMError, match="timed out"):
        complete_chat(
            [{"role": "user", "content": "hello"}],
            settings=settings,
            client=mock_client,
            sleep=lambda _seconds: None,
        )


def test_complete_chat_raises_llm_error_on_empty_response():
    settings = Settings(llm_provider="meta", meta_model_api_key="test-key")
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content=""))]
    )

    with pytest.raises(LLMError, match="empty"):
        complete_chat([{"role": "user", "content": "hello"}], settings=settings, client=mock_client)


def _settings(**overrides) -> Settings:
    base = {"llm_provider": "meta", "meta_model_api_key": "test-key", "llm_model": "muse-spark-1.1"}
    base.update(overrides)
    return Settings(**base)


def test_complete_chat_retries_transient_error_then_succeeds():
    client = _SequenceClient([_timeout(), _connection_error(), _content_response("recovered")])
    slept: list[float] = []

    result = complete_chat(
        [{"role": "user", "content": "hi"}],
        settings=_settings(llm_max_retries=2, llm_retry_backoff_seconds=0.5),
        client=client,
        sleep=slept.append,
    )

    assert result.content == "recovered"
    assert client.chat.completions._items == []  # all three scripted calls consumed
    # Backoff grows with the attempt number (0.5 * 1, then 0.5 * 2).
    assert slept == [0.5, 1.0]


def test_complete_chat_retries_rate_limit_error():
    client = _SequenceClient([_status_exc(RateLimitError, 429), _content_response("ok")])

    result = complete_chat(
        [{"role": "user", "content": "hi"}],
        settings=_settings(llm_max_retries=2),
        client=client,
        sleep=lambda _s: None,
    )

    assert result.content == "ok"


def test_complete_chat_raises_after_exhausting_retries():
    client = _SequenceClient([_timeout(), _timeout(), _timeout()])

    with pytest.raises(LLMError, match="after 3 attempt"):
        complete_chat(
            [{"role": "user", "content": "hi"}],
            settings=_settings(llm_max_retries=2),
            client=client,
            sleep=lambda _s: None,
        )


def test_complete_chat_does_not_retry_non_transient_error():
    auth_error = _status_exc(AuthenticationError, 401)
    client = _SequenceClient([auth_error, _content_response("unreached")])

    with pytest.raises(LLMError):
        complete_chat(
            [{"role": "user", "content": "hi"}],
            settings=_settings(llm_max_retries=3),
            client=client,
            sleep=lambda _s: None,
        )

    # Only the first (auth) call happened; retries were not attempted.
    assert len(client.chat.completions.calls) == 1


def test_complete_chat_passes_response_format_when_provided():
    client = _SequenceClient([_content_response("{}")])
    response_format = {"type": "json_schema", "json_schema": {"name": "r", "schema": {}}}

    complete_chat(
        [{"role": "user", "content": "hi"}],
        settings=_settings(),
        client=client,
        response_format=response_format,
    )

    assert client.chat.completions.calls[0]["response_format"] == response_format


def test_complete_chat_omits_response_format_when_not_provided():
    client = _SequenceClient([_content_response("{}")])

    complete_chat([{"role": "user", "content": "hi"}], settings=_settings(), client=client)

    assert "response_format" not in client.chat.completions.calls[0]


def test_complete_chat_degrades_when_response_format_rejected():
    # First call (with response_format) 400s; retry without it must succeed.
    client = _SequenceClient([_status_exc(BadRequestError, 400), _content_response("degraded")])
    response_format = {"type": "json_schema", "json_schema": {"name": "r", "schema": {}}}

    result = complete_chat(
        [{"role": "user", "content": "hi"}],
        settings=_settings(),
        client=client,
        response_format=response_format,
        sleep=lambda _s: None,
    )

    assert result.content == "degraded"
    assert "response_format" in client.chat.completions.calls[0]
    assert "response_format" not in client.chat.completions.calls[1]
