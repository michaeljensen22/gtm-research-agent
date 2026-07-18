import json
from types import SimpleNamespace

import httpx
import pytest
from openai import APITimeoutError

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMConfigurationError, LLMError
from gtm_research_agent.services.llm.client import (
    STOP_REASON_COMPLETED,
    STOP_REASON_MAX_ITERATIONS,
    STOP_REASON_MODEL_STOPPED,
    complete_agentic,
)


def _tool_call(call_id: str, name: str, arguments: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


def _response(*, content=None, tool_calls=None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _FakeCompletions:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeClient:
    def __init__(self, responses):
        self.chat = SimpleNamespace(completions=_FakeCompletions(responses))
        self.closed = False

    def close(self):
        self.closed = True


def _settings() -> Settings:
    return Settings(llm_provider="meta", meta_model_api_key="test-key", llm_model="muse-spark-1.1")


TOOLS = [{"type": "function", "function": {"name": "list_pages", "parameters": {"type": "object", "properties": {}}}}]


def test_complete_agentic_runs_tools_until_complete():
    client = _FakeClient(
        [
            _response(tool_calls=[_tool_call("c1", "list_pages", {})]),
            _response(tool_calls=[_tool_call("c2", "submit_report", {"ok": True})]),
        ]
    )
    executed = []
    completed = {"done": False}

    def execute_tool(name, arguments):
        executed.append(name)
        if name == "submit_report":
            completed["done"] = True
        return json.dumps({"status": "ok"})

    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    result = complete_agentic(
        messages,
        tools=TOOLS,
        execute_tool=execute_tool,
        is_complete=lambda: completed["done"],
        settings=_settings(),
        client=client,
        max_iterations=8,
    )

    assert result.stop_reason == STOP_REASON_COMPLETED
    assert result.iterations == 2
    assert result.tool_calls == 2
    assert executed == ["list_pages", "submit_report"]
    # Loop appended assistant + tool messages for each turn.
    assert any(m.get("role") == "tool" for m in messages)


def test_complete_agentic_stops_when_model_returns_no_tools():
    client = _FakeClient([_response(content="I'm done")])

    result = complete_agentic(
        [{"role": "user", "content": "u"}],
        tools=TOOLS,
        execute_tool=lambda name, args: "{}",
        is_complete=lambda: False,
        settings=_settings(),
        client=client,
        max_iterations=5,
    )

    assert result.stop_reason == STOP_REASON_MODEL_STOPPED
    assert result.iterations == 1
    assert result.tool_calls == 0


def test_complete_agentic_hits_max_iterations():
    # Model keeps calling a tool and never completes.
    client = _FakeClient([_response(tool_calls=[_tool_call(f"c{i}", "list_pages", {})]) for i in range(5)])

    result = complete_agentic(
        [{"role": "user", "content": "u"}],
        tools=TOOLS,
        execute_tool=lambda name, args: "{}",
        is_complete=lambda: False,
        settings=_settings(),
        client=client,
        max_iterations=3,
    )

    assert result.stop_reason == STOP_REASON_MAX_ITERATIONS
    assert result.iterations == 3
    assert result.tool_calls == 3


def test_complete_agentic_nudges_then_completes():
    # Model finishes in plain text on turn 1, then submits after the nudge.
    client = _FakeClient(
        [
            _response(content="Here is my report in plain text."),
            _response(tool_calls=[_tool_call("c1", "submit_report", {"ok": True})]),
        ]
    )
    completed = {"done": False}

    def execute_tool(name, arguments):
        if name == "submit_report":
            completed["done"] = True
        return json.dumps({"status": "ok"})

    messages = [{"role": "user", "content": "u"}]
    result = complete_agentic(
        messages,
        tools=TOOLS,
        execute_tool=execute_tool,
        is_complete=lambda: completed["done"],
        settings=_settings(),
        client=client,
        max_iterations=8,
        submit_nudge_retries=2,
    )

    assert result.stop_reason == STOP_REASON_COMPLETED
    # The nudge was injected as a user message asking for submit_report.
    assert any(
        m.get("role") == "user" and "submit_report" in m.get("content", "")
        for m in messages[1:]
    )
    # Nudge turn did not consume the tool-calling budget.
    assert result.iterations == 1


def test_complete_agentic_nudge_budget_exhausted_stops():
    # Model refuses to call any tool; nudges are bounded, then the loop stops.
    client = _FakeClient([_response(content=f"still text {i}") for i in range(3)])

    result = complete_agentic(
        [{"role": "user", "content": "u"}],
        tools=TOOLS,
        execute_tool=lambda name, args: "{}",
        is_complete=lambda: False,
        settings=_settings(),
        client=client,
        max_iterations=8,
        submit_nudge_retries=2,
    )

    assert result.stop_reason == STOP_REASON_MODEL_STOPPED
    # Exactly the initial turn + 2 nudges — the loop did not run unbounded.
    assert len(client.chat.completions.calls) == 3


def _timeout() -> APITimeoutError:
    return APITimeoutError(httpx.Request("POST", "https://api.test/v1/chat/completions"))


def test_complete_agentic_retries_transient_error_then_succeeds():
    # A transient failure on the first request is retried, then the model stops.
    client = _FakeClient([_timeout(), _response(content="done")])

    result = complete_agentic(
        [{"role": "user", "content": "u"}],
        tools=TOOLS,
        execute_tool=lambda name, args: "{}",
        is_complete=lambda: False,
        settings=_settings(),
        client=client,
        max_iterations=5,
        sleep=lambda _s: None,
    )

    assert result.stop_reason == STOP_REASON_MODEL_STOPPED
    assert result.iterations == 1


def test_complete_agentic_raises_after_exhausting_retries():
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_model="muse-spark-1.1",
        llm_max_retries=1,
    )
    client = _FakeClient([_timeout(), _timeout()])

    with pytest.raises(LLMError, match="after 2 attempt"):
        complete_agentic(
            [{"role": "user", "content": "u"}],
            tools=TOOLS,
            execute_tool=lambda name, args: "{}",
            is_complete=lambda: False,
            settings=settings,
            client=client,
            max_iterations=5,
            sleep=lambda _s: None,
        )


def test_complete_agentic_raises_when_api_key_missing():
    with pytest.raises(LLMConfigurationError):
        complete_agentic(
            [{"role": "user", "content": "u"}],
            tools=TOOLS,
            execute_tool=lambda name, args: "{}",
            is_complete=lambda: False,
            settings=Settings(llm_provider="meta", meta_model_api_key=""),
            client=_FakeClient([_response(content="x")]),
        )
