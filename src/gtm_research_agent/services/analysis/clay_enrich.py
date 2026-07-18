"""Optional, paid company enrichment for the agentic researcher, via the Clay CLI.

``web_search`` / ``fetch_url`` are free and keyless; ``clay_enrich`` is different — Clay
is a **paid** GTM data-enrichment platform, so this capability is OPTIONAL and
disabled by default. It gives the agent firmographics / headcount / tech-stack /
funding that aren't published on a company's website.

The concrete backend sits behind the ``ClayEnrichmentProvider`` protocol so it can be
swapped and so unit tests inject a fake and never shell out. The shipped
implementation is ``ClayCliEnrichmentProvider``, which shells out to the **Clay CLI**
as a subprocess. Auth is a browser-OAuth session created by ``clay login`` and stored
on disk under ``CLAY_CONFIG_HOME`` / ``XDG_CONFIG_HOME``. Enrichment is a **routine**,
run **asynchronously**: start a run, then poll ``clay routines runs get`` until the
item reaches a terminal status (or we hit the timeout / poll cap). Categorical exit
codes (0 ok, 2 validation, 3 auth, 5 network, 6 not-found) map onto clean error results.

``build_clay_provider`` returns the CLI provider when company enrich is enabled+configured,
or when a find-people / enrich-person routine id is set (so prospecting and people tools
work without requiring company enrich). Agentic ``clay_enrich`` tool offering is still
gated separately on the company-enrich flag + routine.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger

logger = get_logger(__name__)

# Terminal per-item statuses returned by ``clay routines runs get``.
_TERMINAL_STATUSES = {"complete", "completed", "failed", "error"}

# Categorical exit codes documented for the Clay CLI. Anything nonzero is an error;
# these get a clearer, category-specific message.
_EXIT_CODE_MESSAGES = {
    2: "validation error",
    3: "auth error (run `clay login`)",
    5: "network error",
    6: "not found",
}


@dataclass(frozen=True)
class ClayEnrichmentResult:
    """Outcome of one enrichment run, normalized across providers.

    ``status`` is one of ``"ok"`` / ``"error"`` / ``"timeout"``. ``data`` holds the
    parsed enrichment payload (empty on failure), ``credits_used`` the credits the run
    consumed when the CLI reports it (0 otherwise), and ``error`` a human-readable
    message when ``status`` isn't ``"ok"``.
    """

    status: str
    data: dict[str, Any] = field(default_factory=dict)
    credits_used: int = 0
    error: str | None = None


@runtime_checkable
class ClayEnrichmentProvider(Protocol):
    """A Clay enrichment backend the toolbox can call.

    Implementations MUST NOT raise for expected failures (bad input, auth, network,
    timeout, over-budget) — they return a ``ClayEnrichmentResult`` with a non-``ok``
    status so the agent's loop keeps running.
    """

    def enrich(
        self, domain: str, entity_type: str, fields: list[str]
    ) -> ClayEnrichmentResult: ...

    def find_people(self, domain: str) -> ClayEnrichmentResult: ...

    def enrich_person(
        self, *, linkedin_url: str = "", email: str = ""
    ) -> ClayEnrichmentResult: ...


@dataclass(frozen=True)
class _CliResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


class ClayCliEnrichmentProvider:
    """``ClayEnrichmentProvider`` backed by the ``clay`` CLI (subprocess).

    Never uses ``shell=True`` — every invocation is a list argv against
    ``settings.clay_cli_path``. Relies entirely on an existing ``clay login`` session;
    it never reads or passes credentials itself.
    """

    def __init__(self, settings: Settings) -> None:
        self._cli_path = settings.clay_cli_path
        self._routine_id = settings.clay_enrich_routine_id
        self._find_people_routine_id = settings.clay_find_people_routine_id.strip()
        self._enrich_person_routine_id = settings.clay_enrich_person_routine_id.strip()
        self._default_entity_type = settings.clay_enrich_entity_type
        self._input_key = settings.clay_enrich_input_key or "Company Identifier"
        self._timeout_seconds = settings.clay_enrich_timeout_seconds
        self._poll_interval_seconds = settings.clay_enrich_poll_interval_seconds
        self._max_polls = settings.clay_enrich_max_polls
        self._max_credits_per_run = settings.clay_enrich_max_credits_per_run

    # -- Public API ---------------------------------------------------------

    def enrich(
        self, domain: str, entity_type: str, fields: list[str]
    ) -> ClayEnrichmentResult:
        domain = domain.strip()
        if not domain:
            return ClayEnrichmentResult(status="error", error="domain is required")
        entity_type = (entity_type or self._default_entity_type).strip() or "company"
        del fields  # hint only; routine output shape is fixed

        preflight_error = self._preflight_credit_check(self._routine_id)
        if preflight_error is not None:
            return ClayEnrichmentResult(status="error", error=preflight_error)

        return self._run_routine(
            self._routine_id,
            {self._input_key: domain},
            label=domain,
        )

    def find_people(self, domain: str) -> ClayEnrichmentResult:
        domain = domain.strip()
        if not domain:
            return ClayEnrichmentResult(status="error", error="domain is required")
        if not self._find_people_routine_id:
            return ClayEnrichmentResult(
                status="error",
                error="clay find-people routine is not configured",
            )
        preflight_error = self._preflight_credit_check(self._find_people_routine_id)
        if preflight_error is not None:
            return ClayEnrichmentResult(status="error", error=preflight_error)
        return self._run_routine(
            self._find_people_routine_id,
            {"Company Domain": domain},
            label=domain,
        )

    def enrich_person(
        self, *, linkedin_url: str = "", email: str = ""
    ) -> ClayEnrichmentResult:
        linkedin_url = linkedin_url.strip()
        email = email.strip()
        if not linkedin_url and not email:
            return ClayEnrichmentResult(
                status="error",
                error="linkedin_url or email is required",
            )
        if not self._enrich_person_routine_id:
            return ClayEnrichmentResult(
                status="error",
                error="clay enrich-person routine is not configured",
            )
        preflight_error = self._preflight_credit_check(self._enrich_person_routine_id)
        if preflight_error is not None:
            return ClayEnrichmentResult(status="error", error=preflight_error)
        inputs: dict[str, str] = {}
        if linkedin_url:
            inputs["Professional Profile URL"] = linkedin_url
        if email:
            inputs["Email"] = email
        return self._run_routine(
            self._enrich_person_routine_id,
            inputs,
            label=linkedin_url or email,
        )

    def _run_routine(
        self, routine_id: str, inputs: dict[str, str], *, label: str
    ) -> ClayEnrichmentResult:
        run_id, start_error = self._start_run(routine_id, inputs)
        if start_error is not None:
            logger.warning(
                "clay enrich start failed",
                extra={
                    "event": "clay_enrich",
                    "domain": label,
                    "status": "error",
                    "error": start_error,
                },
            )
            return ClayEnrichmentResult(status="error", error=start_error)

        result = self._poll_run(run_id, label)
        logger.info(
            "clay enrich",
            extra={
                "event": "clay_enrich",
                "domain": label,
                "run_id": run_id,
                "credits_used": result.credits_used,
                "status": result.status,
                "error": result.error,
            },
        )
        return result

    # -- Steps --------------------------------------------------------------

    def _preflight_credit_check(self, routine_id: str) -> str | None:
        """Return an error message if the routine's estimate exceeds the cap, else None.

        Best-effort: if the CLI call fails or the routine doesn't expose an estimate,
        we do NOT block the run (an undefined estimate is not a guarantee of zero
        cost, but we have nothing to compare against — the timeout/poll caps still
        bound the run). Only a concrete estimate over the cap refuses the run.
        """
        cli = self._run_cli(["routines", "get", routine_id])
        if cli.exit_code != 0:
            return None
        payload = _safe_json(cli.stdout)
        if not isinstance(payload, dict):
            return None
        estimate = _extract_estimated_cost(payload)
        if estimate is None:
            return None
        if estimate > self._max_credits_per_run:
            return (
                f"refused: estimated cost {estimate} credits exceeds cap "
                f"{self._max_credits_per_run} (CLAY_ENRICH_MAX_CREDITS_PER_RUN)"
            )
        return None

    def _start_run(
        self, routine_id: str, inputs: dict[str, str]
    ) -> tuple[str, str | None]:
        payload = {
            "items": [
                {
                    "id": "1",
                    "inputs": inputs,
                }
            ]
        }
        cli = self._run_cli(
            [
                "routines",
                "runs",
                "start",
                routine_id,
                "--input",
                "-",
            ],
            input_text=json.dumps(payload),
        )
        if cli.timed_out:
            return "", f"clay routines runs start timed out after {self._timeout_seconds}s"
        if cli.exit_code != 0:
            return "", self._error_for(cli, "clay routines runs start failed")

        parsed = _safe_json(cli.stdout)
        run_id = _extract_run_id(parsed)
        if not run_id:
            return "", "clay routines runs start returned no run id"
        return run_id, None

    def _poll_run(self, run_id: str, domain: str) -> ClayEnrichmentResult:
        deadline = time.monotonic() + self._timeout_seconds
        for attempt in range(self._max_polls):
            # Wait between polls (not before the first): the run was just started, so
            # spacing subsequent polls by the interval is what lets an async run reach
            # a terminal status without hammering the CLI.
            if attempt > 0:
                time.sleep(self._poll_interval_seconds)
            if time.monotonic() >= deadline:
                break

            cli = self._run_cli(
                ["routines", "runs", "get", run_id, "--limit", "100"]
            )
            if cli.timed_out:
                continue
            if cli.exit_code != 0:
                return ClayEnrichmentResult(
                    status="error",
                    error=self._error_for(cli, "clay routines runs get failed"),
                )

            parsed = _safe_json(cli.stdout)
            item = _first_item(parsed)
            if item is None:
                continue
            status = str(item.get("status", "")).strip().lower()
            if status not in _TERMINAL_STATUSES:
                continue

            credits = _extract_credits(item, parsed)
            if status in {"failed", "error"}:
                err = item.get("error")
                message = _stringify_error(err) or "enrichment item failed"
                return ClayEnrichmentResult(
                    status="error", credits_used=credits, error=message
                )
            data = item.get("result")
            data = data if isinstance(data, dict) else {"result": data}
            return ClayEnrichmentResult(status="ok", data=data, credits_used=credits)

        return ClayEnrichmentResult(
            status="timeout",
            error=(
                f"clay enrich timed out for {domain} after {self._max_polls} polls / "
                f"{self._timeout_seconds}s"
            ),
        )

    # -- Subprocess helper --------------------------------------------------

    def _run_cli(self, args: list[str], *, input_text: str | None = None) -> _CliResult:
        """Invoke the clay binary as a list argv (never shell=True)."""
        argv = [self._cli_path, *args]
        try:
            completed = subprocess.run(
                argv,
                input=input_text,
                capture_output=True,
                text=True,
                timeout=self._timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return _CliResult(exit_code=-1, stdout="", stderr="", timed_out=True)
        except FileNotFoundError:
            return _CliResult(
                exit_code=127,
                stdout="",
                stderr=f"clay binary not found: {self._cli_path}",
            )
        return _CliResult(
            exit_code=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
        )

    def _error_for(self, cli: _CliResult, prefix: str) -> str:
        category = _EXIT_CODE_MESSAGES.get(cli.exit_code)
        detail = _extract_error_envelope(cli.stderr) or cli.stderr.strip()
        parts = [prefix]
        if category:
            parts.append(f"({category})")
        if detail:
            parts.append(f"- {detail}")
        return " ".join(parts)

# -- Parsing helpers (module-level, defensive) ------------------------------


def _safe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def _extract_run_id(parsed: Any) -> str:
    """Read a run id from the CLI start response, defensively across likely shapes.

    The Clay CLI documents ``routineRunId`` on successful ``routines runs start``.
    """
    if not isinstance(parsed, dict):
        return ""
    for key in ("routineRunId", "routine_run_id", "runId", "run_id", "id"):
        value = parsed.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    run = parsed.get("run")
    if isinstance(run, dict):
        for key in ("id", "runId", "run_id", "routineRunId"):
            value = run.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""




def _first_item(parsed: Any) -> dict[str, Any] | None:
    """Return the first per-item result from a ``runs get`` response."""
    if not isinstance(parsed, dict):
        return None
    for key in ("data", "items", "results"):
        seq = parsed.get(key)
        if isinstance(seq, list) and seq:
            first = seq[0]
            return first if isinstance(first, dict) else None
    return None


def _extract_credits(item: dict[str, Any], parsed: Any) -> int:
    """Pull credits consumed from the item or run envelope, if reported."""
    for source in (item, parsed if isinstance(parsed, dict) else {}):
        for key in ("credits_used", "creditsUsed", "creditCost", "credits"):
            value = source.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                return int(value)
    return 0


def _extract_estimated_cost(payload: dict[str, Any]) -> int | None:
    """Read ``estimatedCreditCost.perRun`` (or a scalar estimate) if present."""
    estimate = payload.get("estimatedCreditCost")
    if isinstance(estimate, dict):
        per_run = estimate.get("perRun")
        if isinstance(per_run, (int, float)) and not isinstance(per_run, bool):
            return int(per_run)
        return None
    if isinstance(estimate, (int, float)) and not isinstance(estimate, bool):
        return int(estimate)
    return None


def _extract_error_envelope(stderr: str) -> str:
    """Extract a message from the CLI's typed JSON error envelope on stderr."""
    parsed = _safe_json(stderr)
    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict):
            message = err.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()
        if isinstance(err, str) and err.strip():
            return err.strip()
    return ""


def _stringify_error(err: Any) -> str:
    if isinstance(err, dict):
        message = err.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
        return json.dumps(err)
    if err is None:
        return ""
    return str(err)


def build_clay_provider(settings: Settings) -> ClayEnrichmentProvider | None:
    """Return a Clay CLI provider when any Clay routine capability is configured.

    Instantiates when **any** of:
    - company enrich: ``enable_clay_enrich`` and ``clay_enrich_routine_id``
    - find-people: ``clay_find_people_routine_id`` (required for prospecting)
    - enrich-person: ``clay_enrich_person_routine_id``

    Returning ``None`` means no Clay backend is available. Agentic tool schemas still
    gate ``clay_enrich`` on company enrich being enabled+configured; find-people /
    enrich-person tools use their own routine-id flags.
    """
    company_ready = settings.enable_clay_enrich and bool(
        settings.clay_enrich_routine_id.strip()
    )
    find_people_ready = bool(settings.clay_find_people_routine_id.strip())
    enrich_person_ready = bool(settings.clay_enrich_person_routine_id.strip())
    if not (company_ready or find_people_ready or enrich_person_ready):
        return None
    return ClayCliEnrichmentProvider(settings)


def is_clay_company_enrich_ready(settings: Settings) -> bool:
    """Whether the paid clay_enrich company tool should be offered to the agent."""
    return settings.enable_clay_enrich and bool(settings.clay_enrich_routine_id.strip())


def build_prospecting_clay_provider(settings: Settings) -> ClayEnrichmentProvider | None:
    """Return a Clay CLI provider for prospecting when find-people is configured.

    Prospecting requires ``clay_find_people`` even when company enrich is off, so this
    does not gate on ``enable_clay_enrich`` / company routine id.
    """
    if not settings.is_clay_find_people_configured():
        return None
    return ClayCliEnrichmentProvider(settings)
