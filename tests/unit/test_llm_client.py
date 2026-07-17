from unittest.mock import MagicMock, patch

import pytest
from openai import APITimeoutError

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMConfigurationError, LLMError
from gtm_research_agent.services.llm.client import build_llm_client, complete_chat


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
    settings = Settings(llm_provider="meta", meta_model_api_key="test-key")
    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = APITimeoutError(MagicMock())

    with pytest.raises(LLMError, match="timed out"):
        complete_chat([{"role": "user", "content": "hello"}], settings=settings, client=mock_client)


def test_complete_chat_raises_llm_error_on_empty_response():
    settings = Settings(llm_provider="meta", meta_model_api_key="test-key")
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content=""))]
    )

    with pytest.raises(LLMError, match="empty"):
        complete_chat([{"role": "user", "content": "hello"}], settings=settings, client=mock_client)
