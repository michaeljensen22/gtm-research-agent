"""Fully offline tests for the Clay CLI enrichment provider.

Monkeypatches ``subprocess.run`` and ``time.sleep`` so the suite NEVER shells out to
the real ``clay`` binary or actually sleeps. Covers start → poll → terminal
transitions, timeouts, and error paths deterministically.
"""

import json
from types import SimpleNamespace

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.analysis import clay_enrich
from gtm_research_agent.services.analysis.clay_enrich import (
    ClayCliEnrichmentProvider,
    ClayEnrichmentProvider,
    ClayEnrichmentResult,
    build_clay_provider,
)

_ROUTINE_ID = "function:tbl_abc123"


def _settings(**overrides) -> Settings:
    base = {
        "enable_clay_enrich": True,
        "clay_enrich_routine_id": _ROUTINE_ID,
        "clay_enrich_max_polls": 5,
        "clay_enrich_poll_interval_seconds": 0.0,
        "clay_enrich_max_credits_per_run": 25,
    }
    base.update(overrides)
    return Settings(**base)


class _FakeRunner:
    """Records argv/stdin and returns scripted CompletedProcess-like results."""

    def __init__(self, handler):
        self._handler = handler
        self.calls: list[list[str]] = []
        self.inputs: list[str | None] = []

    def __call__(
        self, argv, input=None, capture_output=True, text=True, timeout=None, check=False
    ):
        # Never shell=True; always a list argv. Record for assertions.
        assert isinstance(argv, list)
        self.calls.append(list(argv))
        self.inputs.append(input)
        returncode, stdout, stderr = self._handler(list(argv), input)
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _install(monkeypatch, handler) -> _FakeRunner:
    runner = _FakeRunner(handler)
    monkeypatch.setattr(clay_enrich.subprocess, "run", runner)
    monkeypatch.setattr(clay_enrich.time, "sleep", lambda _s: None)
    return runner


def _sub(argv: list[str]) -> list[str]:
    return argv[1:]


def test_cli_provider_is_a_clay_enrichment_provider():
    provider = ClayCliEnrichmentProvider(_settings())
    assert isinstance(provider, ClayEnrichmentProvider)


def test_happy_path_start_then_poll_pending_then_complete(monkeypatch):
    poll = {"n": 0}

    def handler(argv, stdin):
        sub = _sub(argv)
        if sub[:2] == ["routines", "get"]:
            return 0, json.dumps({"estimatedCreditCost": {"perRun": 5}}), ""
        if sub[:3] == ["routines", "runs", "start"]:
            return 0, json.dumps({"runId": "run_1"}), ""
        if sub[:3] == ["routines", "runs", "get"]:
            poll["n"] += 1
            if poll["n"] == 1:
                return 0, json.dumps({"data": [{"status": "pending"}]}), ""
            return (
                0,
                json.dumps(
                    {
                        "data": [
                            {
                                "status": "complete",
                                "result": {"headcount": 250, "industry": "SaaS"},
                                "creditsUsed": 5,
                            }
                        ]
                    }
                ),
                "",
            )
        return 1, "", "unexpected command"

    runner = _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings()).enrich(
        "acme.com", "company", ["headcount", "firmographics"]
    )

    assert result.status == "ok"
    assert result.data == {"headcount": 250, "industry": "SaaS"}
    assert result.credits_used == 5
    assert result.error is None

    # Assert argv shape of the start call: binary, subcommands, routine id.
    # Real Clay CLI has no --entity-type on `routines runs start`.
    start_call = next(c for c in runner.calls if _sub(c)[:3] == ["routines", "runs", "start"])
    assert start_call[0] == "clay"
    assert _ROUTINE_ID in start_call
    assert "--entity-type" not in start_call
    assert "--input" in start_call
    # Domain is sent under clay_enrich_input_key (default: Company Identifier).
    start_stdin = runner.inputs[runner.calls.index(start_call)]
    assert "acme.com" in start_stdin
    item = json.loads(start_stdin)["items"][0]
    assert item["id"] == "1"
    assert item["inputs"]["Company Identifier"] == "acme.com"

    # Poll uses the captured run id and a page limit.
    get_call = next(c for c in runner.calls if _sub(c)[:3] == ["routines", "runs", "get"])
    assert "run_1" in get_call
    assert "--limit" in get_call


def test_timeout_when_item_never_reaches_terminal(monkeypatch):
    def handler(argv, stdin):
        sub = _sub(argv)
        if sub[:2] == ["routines", "get"]:
            return 0, json.dumps({"estimatedCreditCost": {"perRun": 1}}), ""
        if sub[:3] == ["routines", "runs", "start"]:
            return 0, json.dumps({"runId": "run_x"}), ""
        if sub[:3] == ["routines", "runs", "get"]:
            return 0, json.dumps({"data": [{"status": "pending"}]}), ""
        return 1, "", "unexpected"

    runner = _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings(clay_enrich_max_polls=3)).enrich(
        "acme.com", "company", []
    )

    assert result.status == "timeout"
    assert result.error is not None
    # Bounded by the poll cap — exactly 3 poll attempts, never unbounded.
    poll_calls = [c for c in runner.calls if _sub(c)[:3] == ["routines", "runs", "get"]]
    assert len(poll_calls) == 3


def test_auth_failure_exit_code_3(monkeypatch):
    def handler(argv, stdin):
        sub = _sub(argv)
        if sub[:2] == ["routines", "get"]:
            return 0, json.dumps({"estimatedCreditCost": {"perRun": 1}}), ""
        if sub[:3] == ["routines", "runs", "start"]:
            return 3, "", json.dumps({"error": {"code": "auth", "message": "not logged in"}})
        return 1, "", "unexpected"

    _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings()).enrich("acme.com", "company", [])

    assert result.status == "error"
    assert "auth" in result.error
    assert "not logged in" in result.error


def test_validation_failure_exit_code_2(monkeypatch):
    def handler(argv, stdin):
        sub = _sub(argv)
        if sub[:2] == ["routines", "get"]:
            return 0, json.dumps({"estimatedCreditCost": {"perRun": 1}}), ""
        if sub[:3] == ["routines", "runs", "start"]:
            return 2, "", json.dumps({"error": {"message": "bad input"}})
        return 1, "", "unexpected"

    _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings()).enrich("acme.com", "company", [])

    assert result.status == "error"
    assert "validation" in result.error


def test_credit_cap_refusal_does_not_start_a_run(monkeypatch):
    def handler(argv, stdin):
        sub = _sub(argv)
        if sub[:2] == ["routines", "get"]:
            # Estimate blows past the cap (25).
            return 0, json.dumps({"estimatedCreditCost": {"perRun": 100}}), ""
        if sub[:3] == ["routines", "runs", "start"]:
            raise AssertionError("run must NOT start when over the credit cap")
        return 1, "", "unexpected"

    runner = _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings()).enrich("acme.com", "company", [])

    assert result.status == "error"
    assert "cap" in result.error
    # No start/poll call was made — only the preflight get.
    assert all(_sub(c)[:3] != ["routines", "runs", "start"] for c in runner.calls)


def test_failed_item_returns_error_result(monkeypatch):
    def handler(argv, stdin):
        sub = _sub(argv)
        if sub[:2] == ["routines", "get"]:
            return 0, json.dumps({"estimatedCreditCost": {"perRun": 1}}), ""
        if sub[:3] == ["routines", "runs", "start"]:
            return 0, json.dumps({"runId": "run_1"}), ""
        if sub[:3] == ["routines", "runs", "get"]:
            return (
                0,
                json.dumps(
                    {"data": [{"status": "failed", "error": {"message": "no match found"}}]}
                ),
                "",
            )
        return 1, "", "unexpected"

    _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings()).enrich("acme.com", "company", [])

    assert result.status == "error"
    assert "no match found" in result.error


def test_missing_run_id_is_a_clean_error(monkeypatch):
    def handler(argv, stdin):
        sub = _sub(argv)
        if sub[:2] == ["routines", "get"]:
            return 0, json.dumps({}), ""
        if sub[:3] == ["routines", "runs", "start"]:
            return 0, json.dumps({"status": "started"}), ""
        return 1, "", "unexpected"

    _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings()).enrich("acme.com", "company", [])

    assert result.status == "error"
    assert "run id" in result.error


def test_empty_domain_short_circuits_without_calling_cli(monkeypatch):
    def handler(argv, stdin):
        raise AssertionError("CLI must not be called for an empty domain")

    runner = _install(monkeypatch, handler)

    result = ClayCliEnrichmentProvider(_settings()).enrich("   ", "company", [])

    assert result.status == "error"
    assert runner.calls == []


# --- build_clay_provider factory gating ------------------------------------


def test_build_clay_provider_none_when_nothing_configured():
    settings = Settings(
        enable_clay_enrich=False,
        clay_enrich_routine_id="",
        clay_find_people_routine_id="",
        clay_enrich_person_routine_id="",
    )
    assert build_clay_provider(settings) is None


def test_build_clay_provider_none_when_company_flag_off_even_with_routine():
    settings = Settings(
        enable_clay_enrich=False,
        clay_enrich_routine_id=_ROUTINE_ID,
        clay_find_people_routine_id="",
        clay_enrich_person_routine_id="",
    )
    assert build_clay_provider(settings) is None


def test_build_clay_provider_none_when_routine_id_empty():
    settings = Settings(enable_clay_enrich=True, clay_enrich_routine_id="")
    assert build_clay_provider(settings) is None


def test_build_clay_provider_returns_cli_provider_when_enabled_and_configured():
    settings = Settings(
        enable_clay_enrich=True,
        clay_enrich_routine_id=_ROUTINE_ID,
    )
    provider = build_clay_provider(settings)
    assert isinstance(provider, ClayCliEnrichmentProvider)


def test_build_clay_provider_returns_when_find_people_only():
    settings = Settings(
        enable_clay_enrich=False,
        clay_enrich_routine_id="",
        clay_find_people_routine_id="function:find_people",
    )
    provider = build_clay_provider(settings)
    assert isinstance(provider, ClayCliEnrichmentProvider)


def test_build_prospecting_clay_provider_requires_find_people():
    from gtm_research_agent.services.analysis.clay_enrich import (
        build_prospecting_clay_provider,
    )

    assert build_prospecting_clay_provider(
        Settings(clay_find_people_routine_id="")
    ) is None
    provider = build_prospecting_clay_provider(
        Settings(enable_clay_enrich=False, clay_find_people_routine_id="function:fp")
    )
    assert isinstance(provider, ClayCliEnrichmentProvider)





def test_clay_enrichment_result_defaults():
    result = ClayEnrichmentResult(status="ok")
    assert result.data == {}
    assert result.credits_used == 0
    assert result.error is None
