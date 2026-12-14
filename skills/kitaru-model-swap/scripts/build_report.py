#!/usr/bin/env python3
"""Build the Kitaru model-swap report from finished runs.

This file loads finished Kitaru runs and writes the markdown and HTML reports.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import shlex
import statistics
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


SKILL = "kitaru-model-swap"
RUN_FILE_FIELDS = (
    "agent",
    "agent_version",
    "current_model",
    "cohort_version_id",
    "priorities",
    "rule_checks",
    "builtin_checks",
    "tool_policy",
    "thresholds",
    "candidates",
)
THRESHOLD_FIELDS = ("noise_sessions", "clearly_worse_ratio", "too_easy_pass_rate")
BUILTIN_FIELDS = ("cost", "latency", "tool_health")
CANDIDATE_FIELDS = ("model", "source", "run_id", "floor")
PAGE_SIZE = 100


class ReportError(Exception):
    """A problem in the run file or a Kitaru read."""


@dataclass
class CheckRef:
    """An evaluator name and exact version, as in ``answer_correct@6``."""

    name: str
    version: int

    @property
    def label(self) -> str:
        return f"{self.name}@{self.version}"


@dataclass
class Candidate:
    """One model that was replayed."""

    model: str
    source: str
    run_id: str
    floor: bool
    list_price_per_1m: tuple[float, float] | None
    agent_version: str | None = None


@dataclass
class RunSpec:
    """The run file the skill writes before the experiments start."""

    agent: str
    agent_version: str
    current_model: str
    cohort_version_id: str
    priorities: list[str]
    rule_checks: list[CheckRef]
    builtin_checks: dict[str, CheckRef]
    tool_policy: dict[str, Any]
    thresholds: dict[str, float]
    candidates: list[Candidate]
    group_by: str | None
    path: Path
    route: str = "A"


@dataclass
class LoadedRuns:
    """Rows read from Kitaru. Nothing here is written back."""

    replays: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    evaluations: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    sessions: dict[str, dict[str, Any]] = field(default_factory=dict)


def fail(message: str) -> None:
    """Stop with a message on stderr."""
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


def require_mapping(value: Any, field_name: str) -> dict[str, Any]:
    """Return a JSON object or name the field that is not one."""
    if not isinstance(value, dict):
        raise ReportError(f"run file field '{field_name}' must be an object")
    return value


def require_list(value: Any, field_name: str) -> list[Any]:
    """Return a JSON array or name the field that is not one."""
    if not isinstance(value, list) or not value:
        raise ReportError(f"run file field '{field_name}' must be a non-empty list")
    return value


def parse_check(raw: Any, field_name: str) -> CheckRef:
    """Parse ``name@version``."""
    if not isinstance(raw, str) or "@" not in raw:
        raise ReportError(
            f"run file field '{field_name}' must look like 'evaluator@version'"
        )
    name, version_text = raw.rsplit("@", 1)
    if not name or not version_text.isdigit():
        raise ReportError(
            f"run file field '{field_name}' must look like 'evaluator@version'"
        )
    return CheckRef(name, int(version_text))


def _optional_text(raw: Any, field_name: str) -> str | None:
    """Return an optional string field. A blank value counts as absent."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ReportError(f"run file field '{field_name}' must be a string")
    text = raw.strip()
    return text or None


def parse_price(raw: Any, field_name: str) -> tuple[float, float] | None:
    """Parse an optional input/output price per million tokens."""
    if raw is None:
        return None
    price = require_mapping(raw, field_name)
    for key in ("input", "output"):
        if key not in price:
            raise ReportError(f"run file field '{field_name}.{key}' is missing")
        if isinstance(price[key], bool) or not isinstance(price[key], (int, float)):
            raise ReportError(f"run file field '{field_name}.{key}' must be a number")
    return (float(price["input"]), float(price["output"]))


def load_run_file(path: Path) -> RunSpec:
    """Read and check the run file. A missing required field names itself."""
    if not path.is_file():
        raise ReportError(f"run file not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReportError(f"run file is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReportError("run file must be a JSON object")
    for name in RUN_FILE_FIELDS:
        if name not in payload:
            raise ReportError(f"run file is missing required field '{name}'")

    priorities = require_list(payload["priorities"], "priorities")
    if not all(isinstance(item, str) for item in priorities):
        raise ReportError("run file field 'priorities' must be a list of strings")

    rule_checks = [
        parse_check(item, f"rule_checks[{index}]")
        for index, item in enumerate(require_list(payload["rule_checks"], "rule_checks"))
    ]
    builtins_raw = require_mapping(payload["builtin_checks"], "builtin_checks")
    builtin_checks: dict[str, CheckRef] = {}
    for name in BUILTIN_FIELDS:
        if name not in builtins_raw:
            raise ReportError(f"run file is missing required field 'builtin_checks.{name}'")
        builtin_checks[name] = parse_check(builtins_raw[name], f"builtin_checks.{name}")

    thresholds_raw = require_mapping(payload["thresholds"], "thresholds")
    thresholds: dict[str, float] = {}
    for name in THRESHOLD_FIELDS:
        if name not in thresholds_raw:
            raise ReportError(f"run file is missing required field 'thresholds.{name}'")
        value = thresholds_raw[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ReportError(f"run file field 'thresholds.{name}' must be a number")
        thresholds[name] = float(value)

    candidates: list[Candidate] = []
    for index, raw in enumerate(require_list(payload["candidates"], "candidates")):
        prefix = f"candidates[{index}]"
        item = require_mapping(raw, prefix)
        for name in CANDIDATE_FIELDS:
            if name not in item:
                raise ReportError(f"run file is missing required field '{prefix}.{name}'")
        if not isinstance(item["floor"], bool):
            raise ReportError(f"run file field '{prefix}.floor' must be true or false")
        candidates.append(
            Candidate(
                model=str(item["model"]),
                source=str(item["source"]),
                run_id=str(item["run_id"]),
                floor=item["floor"],
                list_price_per_1m=parse_price(
                    item.get("list_price_per_1m"), f"{prefix}.list_price_per_1m"
                ),
                agent_version=_optional_text(item.get("agent_version"), f"{prefix}.agent_version"),
            )
        )

    group_by = payload.get("group_by")
    if group_by is not None and not isinstance(group_by, str):
        raise ReportError("run file field 'group_by' must be a string")

    route = payload.get("path", "A")
    if route not in ("A", "B"):
        raise ReportError('run file field \'path\' must be "A" or "B"')
    if route == "B":
        for index, candidate in enumerate(candidates):
            if not candidate.agent_version:
                raise ReportError(
                    f"run file is missing required field 'candidates[{index}].agent_version'"
                )

    for name in ("agent", "agent_version", "current_model", "cohort_version_id"):
        if not isinstance(payload[name], str) or not payload[name].strip():
            raise ReportError(f"run file field '{name}' must be a non-empty string")
    if not isinstance(payload["tool_policy"], dict):
        raise ReportError("run file field 'tool_policy' must be an object")

    return RunSpec(
        agent=payload["agent"],
        agent_version=payload["agent_version"],
        current_model=payload["current_model"],
        cohort_version_id=payload["cohort_version_id"],
        priorities=list(priorities),
        rule_checks=rule_checks,
        builtin_checks=builtin_checks,
        tool_policy=payload["tool_policy"],
        thresholds=thresholds,
        candidates=candidates,
        group_by=group_by,
        path=path,
        route=route,
    )


class KitaruClient:
    """Read-only Kitaru CLI. Every call sets KITARU_ACTIVE_SKILL."""

    def __init__(self, command: str) -> None:
        self.argv = shlex.split(command)
        if not self.argv:
            raise ReportError("--kitaru-cmd is empty")

    def _run(self, args: list[str]) -> dict[str, Any]:
        env = os.environ.copy()
        env["KITARU_ACTIVE_SKILL"] = SKILL
        try:
            completed = subprocess.run(
                [*self.argv, "--output", "json", *args],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
        except FileNotFoundError as exc:
            raise ReportError(f"could not run {self.argv[0]!r}: {exc}") from exc
        if completed.returncode != 0 and not completed.stdout.strip():
            detail = completed.stderr.strip() or f"exit {completed.returncode}"
            raise ReportError(f"kitaru {' '.join(args)} failed: {detail}")
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise ReportError(f"kitaru {' '.join(args)} did not return JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise ReportError(f"kitaru {' '.join(args)} returned {type(payload).__name__}")
        if payload.get("ok") is False:
            error = payload.get("error") or {}
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise ReportError(f"kitaru {' '.join(args)} failed: {message}")
        return payload

    def page(self, command: list[str], filt: dict[str, Any]) -> list[dict[str, Any]]:
        """Follow next_cursor until the page says it is done."""
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            args = [*command, "--size", str(PAGE_SIZE), "--filter", json.dumps(filt)]
            if cursor:
                args.extend(["--cursor", cursor])
            payload = self._run(args)
            page_items = payload.get("items") or []
            if not isinstance(page_items, list):
                raise ReportError(f"kitaru {' '.join(command)} items was not a list")
            items.extend(item for item in page_items if isinstance(item, dict))
            page = payload.get("page") or {}
            cursor = page.get("next_cursor") if isinstance(page, dict) else None
            truncated = bool(page.get("truncated")) if isinstance(page, dict) else False
            if not cursor or not truncated:
                break
        return items

    def session(self, session_id: str) -> dict[str, Any]:
        """Fetch one session and drop the prompt and answer payloads."""
        payload = self._run(["session", "get", session_id])
        item = payload.get("item")
        if not isinstance(item, dict):
            raise ReportError(f"kitaru session get {session_id} returned no item")
        return trim_session(item)


def trim_session(item: dict[str, Any]) -> dict[str, Any]:
    """Keep the fields the report reads. Drop inputs, outputs, and explanations."""
    tags = []
    for tag in item.get("tags") or []:
        if isinstance(tag, dict) and isinstance(tag.get("name"), str):
            tags.append({"name": tag["name"]})
        elif isinstance(tag, str):
            tags.append({"name": tag})
    tokens = item.get("tokens") if isinstance(item.get("tokens"), dict) else {}
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "external_id": item.get("external_id"),
        "status": item.get("status"),
        "error": item.get("error"),
        "tool_call_count": item.get("tool_call_count"),
        "tokens": {
            "input_tokens": tokens.get("input_tokens"),
            "output_tokens": tokens.get("output_tokens"),
        },
        "tags": tags,
    }


def trim_replay(item: dict[str, Any]) -> dict[str, Any]:
    """Keep replay identity, status, and error."""
    evaluators = []
    for evaluator in item.get("evaluators") or []:
        if not isinstance(evaluator, dict):
            continue
        evaluators.append(
            {
                "evaluator": evaluator.get("evaluator"),
                "version": evaluator.get("version"),
                "params": evaluator.get("params") or {},
            }
        )
    return {
        "id": item.get("id"),
        "experiment_run_id": item.get("experiment_run_id"),
        "baseline_session_id": item.get("baseline_session_id"),
        "result_session_id": item.get("result_session_id"),
        "status": item.get("status"),
        "error": item.get("error"),
        "evaluators": evaluators,
    }


def trim_evaluation(item: dict[str, Any]) -> dict[str, Any]:
    """Keep the verdict fields and a failed check's explanation."""
    kept = {
        "session_id": item.get("session_id"),
        "evaluator_name": item.get("evaluator_name"),
        "evaluator_version": item.get("evaluator_version"),
        "evaluator_params": item.get("evaluator_params") or {},
        "name": item.get("name"),
        "passed": item.get("passed"),
        "score": item.get("score"),
        "value": item.get("value"),
        "data_type": item.get("data_type"),
    }
    explanation = item.get("explanation")
    if isinstance(explanation, str) and explanation.strip():
        kept["explanation"] = explanation.strip()
    return kept


def load_kitaru(client: KitaruClient, spec: RunSpec) -> LoadedRuns:
    """Read every replay, evaluation, and session for the candidates."""
    loaded = LoadedRuns()
    session_ids: set[str] = set()
    for candidate in spec.candidates:
        filt = {"field": "experiment_run_id", "op": "eq", "value": candidate.run_id}
        replays = [trim_replay(item) for item in client.page(["replay", "list"], filt)]
        evaluations = [
            trim_evaluation(item) for item in client.page(["evaluation", "list"], filt)
        ]
        loaded.replays[candidate.run_id] = replays
        loaded.evaluations[candidate.run_id] = evaluations
        for replay in replays:
            for key in ("baseline_session_id", "result_session_id"):
                if isinstance(replay.get(key), str):
                    session_ids.add(replay[key])
    for session_id in sorted(session_ids):
        loaded.sessions[session_id] = client.session(session_id)
    return loaded


@dataclass
class RegressedSession:
    """A session that passed on the current model and failed on the candidate."""

    label: str
    failures: list[str]


@dataclass
class ModelRow:
    """One row of the report, either the current model or a candidate."""

    model: str
    source: str
    floor: bool
    current: bool
    passed: int
    failed_sessions: int
    no_evidence: int
    completed: int
    attempted: int
    failed_replays: int
    tool_misses: int
    token_limit_stops: int
    improved: int
    regressed: int
    unchanged: int
    net_regressions: int | None
    regressed_sessions: list[RegressedSession]
    comparison_no_evidence: int
    cost_per_passed: float | None
    cost_estimated: bool
    input_tokens: float | None
    output_tokens: float | None
    latency_seconds: float | None
    tool_calls: float | None
    list_price_per_1m: tuple[float, float] | None
    verdict: str | None = None
    evidence: str = ""

    @property
    def scored(self) -> int:
        return self.passed + self.failed_sessions

    @property
    def short_name(self) -> str:
        name = self.model.split(":", 1)[1] if ":" in self.model else self.model
        if self.current:
            return f"{name} (current)"
        if self.floor:
            return f"{name} (floor)"
        return name


@dataclass
class ReportModel:
    """Everything section 9 and section 10 ask the report to say."""

    rows: list[ModelRow]
    too_easy: bool
    floor_text: str
    next_step: str
    session_count: int
    infra_failures: int


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    return float(statistics.median(values))


def _check_rows(rows: list[dict[str, Any]], check: CheckRef) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if row.get("evaluator_name") == check.name
        and row.get("evaluator_version") == check.version
    ]


def rule_outcome(row: dict[str, Any]) -> str:
    """Classify one rule row. A ``*_skipped`` name is not applicable."""
    if row.get("passed") is True:
        return "pass"
    if row.get("passed") is False:
        return "fail"
    name = row.get("name") or ""
    if isinstance(name, str) and name.endswith("_skipped"):
        return "na"
    return "no_evidence"


def failed_rule_lines(rows: list[dict[str, Any]], checks: list[CheckRef]) -> list[str]:
    """Name each failed rule check and include its evaluation explanation."""
    lines: list[str] = []
    seen: set[str] = set()
    for check in checks:
        for row in _check_rows(rows, check):
            if rule_outcome(row) != "fail":
                continue
            explanation = row.get("explanation")
            detail = " ".join(explanation.split()) if isinstance(explanation, str) else ""
            line = f"{check.name}: {detail}" if detail else check.name
            if line not in seen:
                seen.add(line)
                lines.append(line)
    return lines


def session_result(rows: list[dict[str, Any]], checks: list[CheckRef]) -> str:
    """Pass only when every applicable rule passed. Not-applicable rules drop out."""
    states: list[str] = []
    for check in checks:
        outcomes = [rule_outcome(row) for row in _check_rows(rows, check)]
        if not outcomes:
            states.append("no_evidence")
        elif "fail" in outcomes:
            states.append("fail")
        elif "pass" in outcomes:
            states.append("pass")
        elif all(item == "na" for item in outcomes):
            states.append("na")
        else:
            states.append("no_evidence")
    if any(item == "fail" for item in states):
        return "fail"
    if any(item == "no_evidence" for item in states):
        return "no_evidence"
    applicable = [item for item in states if item != "na"]
    if applicable and all(item == "pass" for item in applicable):
        return "pass"
    return "no_evidence"


def _measurement(rows: list[dict[str, Any]], check: CheckRef, row_name: str) -> dict[str, Any] | None:
    for row in _check_rows(rows, check):
        if row.get("name") == row_name:
            return row
    return None


def cost_value(rows: list[dict[str, Any]], check: CheckRef) -> float | None:
    """USD from kitaru/cost. ``unavailable`` and a missing score are empty."""
    row = _measurement(rows, check, "cost")
    if row is None or row.get("value") == "unavailable" or row.get("score") is None:
        return None
    return float(row["score"])


def latency_value(rows: list[dict[str, Any]], check: CheckRef) -> float | None:
    row = _measurement(rows, check, "latency_seconds")
    if row is None or row.get("score") is None:
        return None
    return float(row["score"])


def estimate_cost(session: dict[str, Any] | None, price: tuple[float, float] | None) -> float | None:
    """List price times the session's recorded input and output tokens."""
    if session is None or price is None:
        return None
    tokens = session.get("tokens") or {}
    incoming = tokens.get("input_tokens")
    outgoing = tokens.get("output_tokens")
    if incoming is None or outgoing is None:
        return None
    return float(incoming) / 1_000_000 * price[0] + float(outgoing) / 1_000_000 * price[1]


def is_tool_miss(error: Any) -> bool:
    return isinstance(error, str) and "No history result for tool" in error


def is_token_limit(error: Any) -> bool:
    if not isinstance(error, str):
        return False
    text = error.lower()
    if "context length" in text or "maximum context" in text:
        return True
    return "token" in text and "limit" in text


def is_infra_failure(error: Any) -> bool:
    if not isinstance(error, str) or is_tool_miss(error) or is_token_limit(error):
        return False
    text = error.lower()
    return any(token in text for token in ("429", "rate limit", "timeout", "timed out", "worker"))


def index_evaluations(loaded: LoadedRuns) -> dict[str, list[dict[str, Any]]]:
    """One copy of each evaluation row, keyed by session id."""
    seen: set[tuple[Any, ...]] = set()
    by_session: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rows in loaded.evaluations.values():
        for row in rows:
            key = (
                row.get("session_id"),
                row.get("evaluator_name"),
                row.get("evaluator_version"),
                row.get("name"),
                json.dumps(row.get("evaluator_params") or {}, sort_keys=True),
            )
            if key in seen:
                continue
            seen.add(key)
            session_id = row.get("session_id")
            if isinstance(session_id, str):
                by_session[session_id].append(row)
    return by_session


def group_label(spec: RunSpec, baseline: dict[str, Any] | None, result: dict[str, Any] | None, fallback: str) -> str:
    """Name a regressed session from the optional grouping key."""
    if not spec.group_by:
        return fallback
    for session in (baseline, result):
        if not session:
            continue
        if spec.group_by == "name" and session.get("name"):
            return str(session["name"])
        if spec.group_by == "external_id" and session.get("external_id"):
            return str(session["external_id"])
        if spec.group_by.startswith("tag:"):
            prefix = spec.group_by[4:]
            for tag in session.get("tags") or []:
                name = tag.get("name") if isinstance(tag, dict) else None
                if isinstance(name, str) and name.startswith(prefix):
                    return name
    return fallback


def _numbers(session_ids: list[str], by_session: dict[str, list[dict[str, Any]]], sessions: dict[str, dict[str, Any]], spec: RunSpec) -> dict[str, Any]:
    """Medians and the cost signal for one model's completed sessions."""
    cost_check = spec.builtin_checks["cost"]
    latency_check = spec.builtin_checks["latency"]
    costs: list[float] = []
    missing_cost = 0
    latencies: list[float] = []
    input_tokens: list[float] = []
    output_tokens: list[float] = []
    tool_calls: list[float] = []
    for session_id in session_ids:
        rows = by_session.get(session_id, [])
        cost = cost_value(rows, cost_check)
        if cost is None:
            missing_cost += 1
        else:
            costs.append(cost)
        latency = latency_value(rows, latency_check)
        if latency is not None:
            latencies.append(latency)
        session = sessions.get(session_id)
        if not session:
            continue
        tokens = session.get("tokens") or {}
        if tokens.get("input_tokens") is not None:
            input_tokens.append(float(tokens["input_tokens"]))
        if tokens.get("output_tokens") is not None:
            output_tokens.append(float(tokens["output_tokens"]))
        if session.get("tool_call_count") is not None:
            tool_calls.append(float(session["tool_call_count"]))
    return {
        "costs": costs,
        "missing_cost": missing_cost,
        "latencies": latencies,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "tool_calls": tool_calls,
    }


def _passed_cost(
    passed_ids: list[str],
    completed_ids: list[str],
    by_session: dict[str, list[dict[str, Any]]],
    sessions: dict[str, dict[str, Any]],
    spec: RunSpec,
    price: tuple[float, float] | None,
) -> tuple[float | None, bool]:
    """Cost per passed task, and whether it is a list-price estimate."""
    if not passed_ids:
        return None, False
    numbers = _numbers(completed_ids, by_session, sessions, spec)
    most_empty = numbers["missing_cost"] > len(completed_ids) / 2
    if not most_empty:
        known = [
            cost
            for session_id in passed_ids
            if (cost := cost_value(by_session.get(session_id, []), spec.builtin_checks["cost"]))
            is not None
        ]
        if known:
            return sum(known) / len(known), False
    estimates = [
        estimate
        for session_id in passed_ids
        if (estimate := estimate_cost(sessions.get(session_id), price)) is not None
    ]
    if price is not None and estimates:
        return sum(estimates) / len(estimates), True
    return None, False


def _replay_counts(replays: list[dict[str, Any]]) -> dict[str, int]:
    completed = 0
    failed = 0
    tool_misses = 0
    token_limits = 0
    infra = 0
    for replay in replays:
        error = replay.get("error")
        if is_tool_miss(error):
            tool_misses += 1
            continue
        if is_token_limit(error):
            token_limits += 1
            continue
        if replay.get("result_session_id"):
            completed += 1
            continue
        failed += 1
        if is_infra_failure(error):
            infra += 1
    return {
        "completed": completed,
        "attempted": len(replays),
        "failed": failed,
        "tool_misses": tool_misses,
        "token_limits": token_limits,
        "infra": infra,
    }


def _count_states(states: list[str]) -> tuple[int, int, int]:
    return (
        sum(item == "pass" for item in states),
        sum(item == "fail" for item in states),
        sum(item == "no_evidence" for item in states),
    )


def compute_report(spec: RunSpec, loaded: LoadedRuns) -> ReportModel:
    """Turn loaded rows into the section 9 metrics and section 10 next step."""
    by_session = index_evaluations(loaded)
    checks = spec.rule_checks
    baseline_ids: list[str] = []
    seen_baselines: set[str] = set()
    pairings: dict[str, list[tuple[str, str, str]]] = {}
    for candidate in spec.candidates:
        pairs: list[tuple[str, str, str]] = []
        for replay in loaded.replays.get(candidate.run_id, []):
            baseline_id = replay.get("baseline_session_id")
            result_id = replay.get("result_session_id")
            if not isinstance(baseline_id, str):
                continue
            if baseline_id not in seen_baselines:
                seen_baselines.add(baseline_id)
                baseline_ids.append(baseline_id)
            if isinstance(result_id, str):
                pairs.append((baseline_id, result_id, replay.get("id") or result_id))
        pairings[candidate.run_id] = pairs

    def state_of(session_id: str) -> str:
        return session_result(by_session.get(session_id, []), checks)

    baseline_states = [state_of(session_id) for session_id in baseline_ids]
    base_pass, base_fail, base_missing = _count_states(baseline_states)
    base_numbers = _numbers(baseline_ids, by_session, loaded.sessions, spec)
    base_cost, _base_estimated = _passed_cost(
        [session_id for session_id, state in zip(baseline_ids, baseline_states) if state == "pass"],
        baseline_ids,
        by_session,
        loaded.sessions,
        spec,
        None,
    )
    current = ModelRow(
        model=spec.current_model,
        source="",
        floor=False,
        current=True,
        passed=base_pass,
        failed_sessions=base_fail,
        no_evidence=base_missing,
        completed=len(baseline_ids),
        attempted=len(baseline_ids),
        failed_replays=0,
        tool_misses=0,
        token_limit_stops=0,
        improved=0,
        regressed=0,
        unchanged=0,
        net_regressions=None,
        regressed_sessions=[],
        comparison_no_evidence=0,
        cost_per_passed=base_cost,
        cost_estimated=False,
        input_tokens=_median(base_numbers["input_tokens"]),
        output_tokens=_median(base_numbers["output_tokens"]),
        latency_seconds=_median(base_numbers["latencies"]),
        tool_calls=_median(base_numbers["tool_calls"]),
        list_price_per_1m=None,
    )

    rows: list[ModelRow] = [current]
    suggestions: list[ModelRow] = []
    floor_row: ModelRow | None = None
    infra = 0
    for candidate in spec.candidates:
        replays = loaded.replays.get(candidate.run_id, [])
        counts = _replay_counts(replays)
        infra += counts["infra"]
        result_ids = [result_id for _baseline, result_id, _label in pairings[candidate.run_id]]
        result_states = [state_of(session_id) for session_id in result_ids]
        passed, failed, missing = _count_states(result_states)
        improved = regressed = unchanged = compared_missing = 0
        regressed_sessions: list[RegressedSession] = []
        for baseline_id, result_id, replay_id in pairings[candidate.run_id]:
            before = state_of(baseline_id)
            after = state_of(result_id)
            if before == "fail" and after == "pass":
                improved += 1
            elif before == "pass" and after == "fail":
                regressed += 1
                regressed_sessions.append(
                    RegressedSession(
                        label=group_label(
                            spec,
                            loaded.sessions.get(baseline_id),
                            loaded.sessions.get(result_id),
                            baseline_id,
                        ),
                        failures=failed_rule_lines(by_session.get(result_id, []), checks),
                    )
                )
            elif before in ("pass", "fail") and after == before:
                unchanged += 1
            else:
                compared_missing += 1
        cost, estimated = _passed_cost(
            [session_id for session_id, state in zip(result_ids, result_states) if state == "pass"],
            result_ids,
            by_session,
            loaded.sessions,
            spec,
            candidate.list_price_per_1m,
        )
        numbers = _numbers(result_ids, by_session, loaded.sessions, spec)
        row = ModelRow(
            model=candidate.model,
            source=candidate.source,
            floor=candidate.floor,
            current=False,
            passed=passed,
            failed_sessions=failed,
            no_evidence=missing,
            completed=counts["completed"],
            attempted=counts["attempted"],
            failed_replays=counts["failed"],
            tool_misses=counts["tool_misses"],
            token_limit_stops=counts["token_limits"],
            improved=improved,
            regressed=regressed,
            unchanged=unchanged,
            net_regressions=regressed - improved,
            regressed_sessions=regressed_sessions,
            comparison_no_evidence=compared_missing,
            cost_per_passed=cost,
            cost_estimated=estimated,
            input_tokens=_median(numbers["input_tokens"]),
            output_tokens=_median(numbers["output_tokens"]),
            latency_seconds=_median(numbers["latencies"]),
            tool_calls=_median(numbers["tool_calls"]),
            list_price_per_1m=candidate.list_price_per_1m,
        )
        if candidate.floor:
            floor_row = row
        else:
            suggestions.append(row)

    ordered = [current, *suggestions]
    if floor_row is not None:
        ordered.append(floor_row)
    too_easy = _sessions_too_easy(ordered, spec)
    _assign_verdicts(suggestions, current, spec, too_easy, ordered)
    floor_text = _floor_text(floor_row, current, ordered, spec, too_easy)
    next_step = _next_step(spec, suggestions, current, too_easy, floor_row, floor_text, infra)
    return ReportModel(
        rows=ordered,
        too_easy=too_easy,
        floor_text=floor_text,
        next_step=next_step,
        session_count=len(baseline_ids),
        infra_failures=infra,
    )


def _sessions_too_easy(rows: list[ModelRow], spec: RunSpec) -> bool:
    floor_rows = [row for row in rows if row.floor]
    others = [row for row in rows if not row.floor and not row.current]
    if not others:
        others = [row for row in rows if not row.floor]
    if not floor_rows or not others:
        return False
    floor = floor_rows[0]
    best = max(row.passed for row in others)
    within_two = abs(floor.passed - best) <= 2
    rate = spec.thresholds["too_easy_pass_rate"]
    all_high = all(row.scored > 0 and row.passed / row.scored >= rate for row in rows)
    return within_two and all_high


def _cost_ratio(row: ModelRow, current: ModelRow) -> float | None:
    if row.cost_per_passed is None or current.cost_per_passed in (None, 0):
        return None
    return row.cost_per_passed / current.cost_per_passed


def _clearly_worse_reasons(row: ModelRow, current: ModelRow, spec: RunSpec) -> list[str]:
    """Cost and speed only. Quality uses net regressions."""
    ratio = spec.thresholds["clearly_worse_ratio"]
    reasons: list[str] = []
    if "cost" in spec.priorities:
        multiple = _cost_ratio(row, current)
        if multiple is not None and multiple > ratio:
            reasons.append("cost")
    if "speed" in spec.priorities and current.latency_seconds is not None:
        # The recorded baseline is not a comparable latency. Speed cannot be
        # clearly worse until the current model is replayed the same way.
        return reasons
    return reasons


def _assign_verdicts(
    suggestions: list[ModelRow],
    current: ModelRow,
    spec: RunSpec,
    too_easy: bool,
    rows: list[ModelRow],
) -> None:
    noise = int(spec.thresholds["noise_sessions"])
    for row in suggestions:
        net = row.net_regressions or 0
        worse = _clearly_worse_reasons(row, current, spec)
        misses = row.tool_misses
        other_failures = row.failed_replays + row.token_limit_stops
        misses_dominate = misses > 0 and misses > other_failures
        conflict = row.improved > 0 and row.regressed > 0 and abs(net) <= noise
        if current.attempted < 15:
            row.verdict = "unclear"
            row.evidence = (
                f"Net regressions { _signed(net) } on {current.attempted} sessions, "
                "which is only a first look."
            )
        elif net >= noise + 1 or worse:
            row.verdict = "doesn't hold up"
            if worse:
                multiple = _cost_ratio(row, current)
                threshold = _format_threshold(spec.thresholds["clearly_worse_ratio"])
                if "cost" in worse and net < 0 and multiple is not None:
                    row.evidence = (
                        f"Better on quality (net regressions −{abs(net)}), but cost per "
                        f"passed task is {_format_ratio(multiple)} the current model, "
                        f"above the {threshold} threshold."
                    )
                elif "cost" in worse and multiple is not None:
                    row.evidence = (
                        f"Net regressions {_signed(net)}. Cost per passed task is "
                        f"{_format_ratio(multiple)} the current model, above the "
                        f"{threshold} threshold."
                    )
                else:
                    row.evidence = (
                        f"Net regressions {_signed(net)}, and it is clearly worse on "
                        f"{', '.join(worse)}."
                    )
            else:
                row.evidence = (
                    f"Net regressions {_signed(net)} on the user's rules, "
                    f"past the noise margin of {noise} sessions."
                )
        elif net in (1, 2) or misses_dominate or too_easy or conflict:
            row.verdict = "unclear"
            if net in (1, 2):
                row.evidence = (
                    f"Net regressions {_signed(net)}. A difference of 1 or 2 sessions "
                    "can come from normal variation in model output, so it's reported "
                    "as unclear rather than as a regression."
                )
            elif too_easy:
                row.evidence = "The floor model also scored this high, so the sessions may be too easy."
            elif misses_dominate:
                row.evidence = "Tool misses are most of the failures, so the comparison is unclear."
            else:
                row.evidence = "Sessions improved and regressed, and the net is inside the noise margin."
        else:
            row.verdict = "holds up"
            row.evidence = (
                f"Net regressions {_signed(net)}, and it is not clearly worse on "
                f"{' or '.join(spec.priorities)}."
            )


def _signed(value: int) -> str:
    if value < 0:
        return f"-{abs(value)}"
    if value > 0:
        return f"+{value}"
    return "0"


def _format_threshold(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{text}×"


def _format_ratio(value: float | None) -> str:
    if value is None:
        return ""
    if value >= 10:
        return f"{value:.0f}×"
    if value >= 2:
        return f"{value:.1f}×"
    return f"{value:.2f}×"


def format_money(amount: float) -> str:
    """Three significant figures, which matches the Hubble hand report."""
    if amount == 0:
        return "$0"
    decimals = max(0, 2 - math.floor(math.log10(abs(amount))))
    return f"${amount:.{decimals}f}"


def _floor_text(
    floor: ModelRow | None,
    current: ModelRow,
    rows: list[ModelRow],
    spec: RunSpec,
    too_easy: bool,
) -> str:
    if floor is None:
        return "No floor model was in this run."
    if too_easy:
        return (
            "The sessions may be too easy. The floor's pass count is within 2 sessions "
            "of the best other model, and every model passed at least "
            f"{_format_threshold(spec.thresholds['too_easy_pass_rate']).rstrip('×')} "
            "of its scored sessions."
        )
    noise = int(spec.thresholds["noise_sessions"])
    net = floor.net_regressions or 0
    multiple = None
    if (
        floor.cost_per_passed not in (None, 0)
        and current.cost_per_passed is not None
    ):
        multiple = current.cost_per_passed / floor.cost_per_passed
    clearly_cheaper = (
        multiple is not None and multiple >= spec.thresholds["clearly_worse_ratio"]
    )
    if net <= noise and clearly_cheaper and multiple is not None:
        about = max(1, round(multiple))
        return (
            "The cheap floor model was within normal variation of your current model "
            f"on these sessions, at about {about}× lower cost per passed task. "
            "It may be worth a larger test. The sessions are not too easy."
        )
    cost_text = _cost_phrase(floor)
    return (
        f"The floor passed {floor.passed}/{floor.scored} scored sessions at {cost_text}. "
        "No conclusion follows from that. The sessions are not too easy."
    )


def _cost_phrase(row: ModelRow) -> str:
    if row.cost_per_passed is None:
        return "unknown (not priced in Kitaru)"
    text = format_money(row.cost_per_passed)
    if row.cost_estimated:
        return f"{text} (estimate from list price)"
    return text


def _next_step(
    spec: RunSpec,
    suggestions: list[ModelRow],
    current: ModelRow,
    too_easy: bool,
    floor: ModelRow | None,
    floor_text: str,
    infra: int,
) -> str:
    if too_easy and floor is not None:
        return (
            f"Add harder sessions and run again. {floor.model} passed about as "
            "many as the best other model, so these sessions look too easy."
        )
    if too_easy:
        return "Add harder sessions and run again. These sessions look too easy."
    if floor is not None and "within normal variation" in floor_text:
        return f"Test the cheap floor model, {floor.model}, on more sessions."
    unclear = [row for row in suggestions if row.verdict == "unclear"]
    if len(unclear) >= 2:
        return (
            f"Replay {current.model} on the same sessions to measure how much "
            "results vary by chance. This is one extra paid run and needs its own approval."
        )
    if "speed" in spec.priorities:
        return (
            f"Replay {current.model} the same way as the candidates. Its latency "
            "is only the original recording, and speed is a priority. This is a "
            "paid run and needs its own approval."
        )
    if infra:
        return (
            "Re-run only the infrastructure failures. That second run needs its own approval."
        )
    missed = [
        row.model
        for row in suggestions
        if row.tool_misses > 0 and row.tool_misses > row.failed_replays + row.token_limit_stops
    ]
    if missed:
        return (
            f"Try passthrough for {', '.join(missed)} on a safe test setup. "
            "That needs a separate approval."
        )
    return "Stop after the report. The comparison is complete enough to decide."


def _fmt_count(value: float | None) -> str:
    if value is None:
        return "n/a"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}"


def _fmt_latency(row: ModelRow) -> str:
    if row.latency_seconds is None:
        return "n/a"
    seconds = f"{row.latency_seconds:.1f} s"
    if row.current:
        return f"{seconds} (original recording, not comparable)"
    return f"{seconds} (median)"


def _fmt_price(price: tuple[float, float] | None) -> str:
    if price is None:
        return "unknown"

    def one(amount: float) -> str:
        text = f"{amount:.4f}".rstrip("0").rstrip(".")
        return f"${text}"

    return f"{one(price[0])} / {one(price[1])} per 1M"


def _fmt_pass_rate(row: ModelRow) -> str:
    text = f"{row.passed}/{row.scored}"
    if row.no_evidence:
        text += f" ({row.no_evidence} no evidence)"
    return text


def _md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _tool_policy_limit(policy: dict[str, Any]) -> str:
    default = policy.get("default")
    default_type = default.get("type") if isinstance(default, dict) else None
    tools = policy.get("tools") if isinstance(policy.get("tools"), dict) else {}
    live = [
        name
        for name, cfg in tools.items()
        if isinstance(cfg, dict) and cfg.get("type") == "passthrough"
    ]
    if default_type == "passthrough":
        return (
            "Tools in this run used passthrough, so they ran live. "
            "A history miss applies when a tool stays on recorded results: "
            "a different argument then fails the replay and counts as a tool miss."
        )
    if live:
        names = ", ".join(str(name) for name in live)
        return (
            f"{names} ran live. Every other tool replayed recorded results, "
            "so a different argument fails the replay and counts as a tool miss."
        )
    return (
        "Tools replayed recorded results. A different tool argument fails "
        "the replay and counts as a tool miss."
    )


def _cost_limit(rows: list[ModelRow]) -> str:
    estimates = [row.short_name for row in rows if row.cost_estimated]
    unknown = [row.short_name for row in rows if row.cost_per_passed is None]
    priced = [
        row.short_name
        for row in rows
        if row.cost_per_passed is not None and not row.cost_estimated
    ]
    parts: list[str] = []
    if priced:
        verb = "uses" if len(priced) == 1 else "use"
        parts.append(f"{', '.join(priced)} {verb} kitaru/cost.")
    if estimates:
        verb = "is" if len(estimates) == 1 else "are"
        parts.append(
            f"{', '.join(estimates)} {verb} an estimate from list price, "
            "because Kitaru had no price for most of those sessions."
        )
    if unknown:
        verb = "is" if len(unknown) == 1 else "are"
        parts.append(
            f"{', '.join(unknown)} {verb} unknown (not priced in Kitaru). "
            "The token columns are filled instead."
        )
    if not parts:
        return "Cost per passed task was not available."
    return " ".join(parts)


TABLE_HEADER = [
    "Model",
    "Pass rate",
    "Completed / attempted",
    "Failed",
    "Tool misses",
    "Cost per passed task",
    "Input tokens per task",
    "Output tokens per task",
    "List price",
    "Latency",
    "Tool calls",
    "Token-limit stops",
]


def _table_cells(row: ModelRow) -> list[str]:
    if row.current:
        completed = failed = misses = stops = "n/a"
    else:
        completed = f"{row.completed}/{row.attempted}"
        failed = str(row.failed_replays)
        misses = str(row.tool_misses)
        stops = str(row.token_limit_stops)
    return [
        row.short_name,
        _fmt_pass_rate(row),
        completed,
        failed,
        misses,
        _cost_phrase(row),
        _fmt_count(row.input_tokens),
        _fmt_count(row.output_tokens),
        _fmt_price(row.list_price_per_1m),
        _fmt_latency(row),
        _fmt_count(row.tool_calls),
        stops,
    ]


def _limit_items(spec: RunSpec, report: ReportModel) -> list[str]:
    """The limits section 9 asks the report to state."""
    items: list[str] = []
    if report.session_count < 15:
        items.append(
            f"This run scored {report.session_count} sessions, so it is a first look. "
            "Under 15 sessions the verdict is unclear."
        )
    elif report.session_count < 30:
        items.append(
            f"This run scored {report.session_count} sessions. "
            "This is smaller than the preferred 30 sessions."
        )
    else:
        items.append(f"This run scored {report.session_count} sessions.")
    noise = int(spec.thresholds["noise_sessions"])
    ratio = _format_threshold(spec.thresholds["clearly_worse_ratio"])
    items.append(
        f"A difference of 1 or 2 sessions can be normal variation. "
        f"The noise margin used here is {noise} sessions."
    )
    items.append(
        f"Clearly worse used a threshold of {ratio}. "
        "Below that, cost or speed counts as no worse. Quality still uses net regressions."
    )
    items.append(_tool_policy_limit(spec.tool_policy))
    no_evidence = sum(row.no_evidence for row in report.rows)
    if no_evidence:
        items.append(
            f"{no_evidence} session results had no evidence. "
            "A check with no evidence is neither a pass nor a fail."
        )
    else:
        items.append(
            "No session in this run lacked evidence. "
            "A check with no evidence is neither a pass nor a fail."
        )
    if report.infra_failures:
        items.append(
            f"{report.infra_failures} replays failed for an infrastructure reason. "
            "A failed run status means at least one replay failed."
        )
    else:
        items.append(
            "No replay failed for an infrastructure reason. "
            "A failed run status means at least one replay failed."
        )
    items.append(
        "The aggregate pairs only the latest 50 replays. This report uses every replay."
    )
    items.append(_cost_limit(report.rows))
    if getattr(spec, "route", "A") == "B":
        items.append(
            "The current model is scored on imported traces from the user's own provider."
        )
        items.append("Replays ran every tool live.")
        items.append("Replay latency isn't comparable with the imported traces.")
    else:
        items.append(
            "The current model is scored on its original recorded sessions, while candidates "
            "run as fresh replays from the same inputs. Some difference can come from that, "
            "not from the model."
        )
        items.append(
            "Replay latency includes worker and agent startup, so it isn't comparable "
            "with the original recordings. The current model's latency is the original recording."
        )
    if "speed" in spec.priorities:
        items.append(
            "Speed is a named priority. It is not judged against the recorded baseline. "
            "A fair comparison needs the current model replayed the same way."
        )
    items.append("The report does not choose a model. You decide whether to switch.")
    return items


def _candidate_version(spec: RunSpec, row: ModelRow) -> str | None:
    """The agent version registered for this candidate on path B."""
    if getattr(spec, "route", "A") != "B":
        return None
    for candidate in spec.candidates:
        if candidate.model == row.model and candidate.agent_version:
            return candidate.agent_version
    return None


def write_markdown(path: Path, spec: RunSpec, report: ReportModel) -> None:
    """Write the section 9 report. This file is the source of truth."""
    lines: list[str] = ["# Model swap report", ""]
    lines.append(f"Agent: {spec.agent} ({spec.agent_version})")
    lines.append("")
    lines.append(f"Current model: {spec.current_model}")
    lines.append("")
    lines.append(f"Priorities: {', '.join(spec.priorities)}")
    lines.append("")
    lines.append("Rule checks: " + ", ".join(check.label for check in spec.rule_checks))
    lines.append("")
    lines.append("## Verdicts")
    lines.append("")
    suggestions = [row for row in report.rows if not row.current and not row.floor]
    if not suggestions:
        lines.append("No suggestions were in this run.")
        lines.append("")
    for row in suggestions:
        lines.append(
            f"Suggested by {row.source}: {row.short_name} {row.verdict} on your agent"
        )
        lines.append("")
        lines.append(row.evidence)
        lines.append("")
    lines.append("The floor is not a suggestion. It has its own section.")
    lines.append("")
    lines.append("## Table")
    lines.append("")
    lines.append("Latency, token counts, and tool calls are medians.")
    lines.append("")
    lines.append("| " + " | ".join(TABLE_HEADER) + " |")
    lines.append("| " + " | ".join("---" for _ in TABLE_HEADER) + " |")
    for row in report.rows:
        lines.append("| " + " | ".join(_md_cell(cell) for cell in _table_cells(row)) + " |")
    lines.append("")
    lines.append("## What changed")
    lines.append("")
    lines.append(
        "A session improved when it fails on the current model and passes on the candidate. "
        "It regressed when the reverse is true. It stayed unchanged when both pass or both fail. "
        "A session with no evidence on either side is counted separately."
    )
    lines.append("")
    for row in report.rows:
        if row.current:
            continue
        lines.append(f"### {row.short_name}")
        lines.append("")
        if row.floor:
            lines.append(f"Floor model. Source: {row.source}.")
        else:
            lines.append(f"Suggested by {row.source}.")
        lines.append("")
        version = _candidate_version(spec, row)
        if version:
            lines.append(f"Agent version: {version}")
            lines.append("")
        net = "n/a" if row.net_regressions is None else _signed(row.net_regressions)
        lines.append(
            f"{row.improved} improved, {row.regressed} regressed, "
            f"{row.unchanged} unchanged. Net regressions {net}."
        )
        lines.append("")
        if row.comparison_no_evidence:
            lines.append(
                f"{row.comparison_no_evidence} sessions had no evidence on one side, "
                "so they are not in those three counts."
            )
            lines.append("")
        if row.regressed_sessions:
            lines.append("Regressed sessions:")
            lines.append("")
            for session in row.regressed_sessions:
                lines.append(f"- {session.label}")
                for failure in session.failures:
                    lines.append(f"  - {failure}")
            lines.append("")
        else:
            lines.append("No sessions regressed.")
            lines.append("")
    lines.append("## Floor model")
    lines.append("")
    lines.append(report.floor_text)
    lines.append("")
    lines.append("## Limits")
    lines.append("")
    for item in _limit_items(spec, report):
        lines.append(f"- {item}")
    lines.append("")
    lines.append("## Next step")
    lines.append("")
    lines.append(report.next_step)
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _esc(value: str) -> str:
    """Escape text. Apostrophes stay, so the source still reads as the report."""
    return html.escape(value, quote=False)


def _bar_chart(title: str, items: list[tuple[str, float, str]]) -> str:
    """One inline SVG bar chart. Values are scaled to the largest bar."""
    width = 720
    label_w = 210
    value_w = 170
    bar_h = 18
    gap = 14
    top = 4
    peak = max((value for _label, value, _text in items), default=0.0)
    if peak <= 0:
        peak = 1.0
    plot_w = width - label_w - value_w
    height = top + max(len(items), 1) * (bar_h + gap)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{html.escape(title, quote=True)}">',
        f"<title>{_esc(title)}</title>",
    ]
    for index, (label, value, text) in enumerate(items):
        y = top + index * (bar_h + gap)
        bar_w = max(0.0, value) / peak * plot_w
        parts.append(
            f'<text x="0" y="{y + 14}" font-size="13" font-family="sans-serif" '
            f'fill="#1c1c1c">{_esc(label)}</text>'
        )
        parts.append(
            f'<rect x="{label_w}" y="{y}" width="{bar_w:.1f}" height="{bar_h}" '
            f'fill="#2f5d50"/>'
        )
        parts.append(
            f'<text x="{label_w + bar_w + 8:.1f}" y="{y + 14}" font-size="13" '
            f'font-family="sans-serif" fill="#1c1c1c">{_esc(text)}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


_PAGE_STYLE = """
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
  line-height: 1.45;
  color: #1c1c1c;
  background: #fff;
  max-width: 1100px;
  margin: 2rem auto;
  padding: 0 1.25rem 3rem;
}
h1 { font-size: 1.6rem; margin-bottom: 0.25rem; }
h2 { font-size: 1.2rem; margin-top: 2rem; }
h3 { font-size: 1rem; margin-bottom: 0.25rem; }
p, li { font-size: 0.95rem; }
.table-wrap { overflow-x: auto; max-width: 100%; }
table { border-collapse: collapse; width: 100%; min-width: 720px; font-size: 0.82rem; }
th, td {
  border: 1px solid #c8c8c8;
  padding: 0.35rem 0.45rem;
  vertical-align: top;
  text-align: left;
}
th { background: #f3f3f3; }
svg { width: 100%; height: auto; }
.note { color: #333; }
@media print {
  @page { margin: 14mm; }
  body { max-width: none; margin: 0; padding: 0; background: #fff; color: #000; }
  h2, h3 { break-after: avoid; }
  table, svg, section { break-inside: avoid; }
  .table-wrap { overflow: visible; }
  table { min-width: 0; width: 100%; font-size: 8pt; }
  th, td { padding: 1px 3px; }
  th { background: #fff; }
  a { color: inherit; text-decoration: none; }
}
"""


def write_html(path: Path, spec: RunSpec, report: ReportModel) -> None:
    """Write the same report as one self-contained page."""
    suggestions = [row for row in report.rows if not row.current and not row.floor]
    pass_items = [
        (
            row.short_name,
            (row.passed / row.scored) if row.scored else 0.0,
            _fmt_pass_rate(row),
        )
        for row in report.rows
    ]
    cost_items = [
        (
            row.short_name,
            row.cost_per_passed if row.cost_per_passed is not None else 0.0,
            _cost_phrase(row),
        )
        for row in report.rows
    ]
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>Model swap report</title>",
        f"<style>{_PAGE_STYLE}</style>",
        "</head>",
        "<body>",
        "<h1>Model swap report</h1>",
        '<p class="note">Print this page to save a PDF. This file stands alone.</p>',
        f"<p>Agent: {_esc(spec.agent)} ({_esc(spec.agent_version)})</p>",
        f"<p>Current model: {_esc(spec.current_model)}</p>",
        f"<p>Priorities: {_esc(', '.join(spec.priorities))}</p>",
        "<p>Rule checks: "
        + _esc(", ".join(check.label for check in spec.rule_checks))
        + "</p>",
        "<h2>Verdicts</h2>",
    ]
    if not suggestions:
        parts.append("<p>No suggestions were in this run.</p>")
    for row in suggestions:
        parts.append(
            f"<p><strong>Suggested by {_esc(row.source)}: "
            f"{_esc(row.short_name)} {_esc(row.verdict or '')} on your agent</strong></p>"
        )
        parts.append(f"<p>{_esc(row.evidence)}</p>")
    parts.append("<p>The floor is not a suggestion. It has its own section.</p>")
    parts.append("<h2>Pass rate</h2>")
    parts.append(_bar_chart("Pass rate per model", pass_items))
    parts.append("<h2>Cost per passed task</h2>")
    parts.append(_bar_chart("Cost per passed task per model", cost_items))
    parts.append("<h2>Table</h2>")
    parts.append("<p>Latency, token counts, and tool calls are medians.</p>")
    parts.append('<div class="table-wrap"><table>')
    parts.append("<thead><tr>" + "".join(f"<th>{_esc(name)}</th>" for name in TABLE_HEADER) + "</tr></thead>")
    parts.append("<tbody>")
    for row in report.rows:
        cells = "".join(f"<td>{_esc(cell)}</td>" for cell in _table_cells(row))
        parts.append(f"<tr>{cells}</tr>")
    parts.append("</tbody></table></div>")
    parts.append("<h2>What changed</h2>")
    parts.append(
        "<p>A session improved when it fails on the current model and passes on the candidate. "
        "It regressed when the reverse is true. It stayed unchanged when both pass or both fail. "
        "A session with no evidence on either side is counted separately.</p>"
    )
    for row in report.rows:
        if row.current:
            continue
        parts.append(f"<h3>{_esc(row.short_name)}</h3>")
        if row.floor:
            parts.append(f"<p>Floor model. Source: {_esc(row.source)}.</p>")
        else:
            parts.append(f"<p>Suggested by {_esc(row.source)}.</p>")
        version = _candidate_version(spec, row)
        if version:
            parts.append(f"<p>Agent version: {_esc(version)}</p>")
        net = "n/a" if row.net_regressions is None else _signed(row.net_regressions)
        parts.append(
            f"<p>{row.improved} improved, {row.regressed} regressed, "
            f"{row.unchanged} unchanged. Net regressions {_esc(net)}.</p>"
        )
        if row.comparison_no_evidence:
            parts.append(
                f"<p>{row.comparison_no_evidence} sessions had no evidence on one side, "
                "so they are not in those three counts.</p>"
            )
        if row.regressed_sessions:
            parts.append("<p>Regressed sessions:</p><ul>")
            for session in row.regressed_sessions:
                parts.append(f"<li>{_esc(session.label)}")
                if session.failures:
                    parts.append("<ul>")
                    for failure in session.failures:
                        parts.append(f"<li>{_esc(failure)}</li>")
                    parts.append("</ul>")
                parts.append("</li>")
            parts.append("</ul>")
        else:
            parts.append("<p>No sessions regressed.</p>")
    parts.append("<h2>Floor model</h2>")
    parts.append(f"<p>{_esc(report.floor_text)}</p>")
    parts.append("<h2>Limits</h2><ul>")
    for item in _limit_items(spec, report):
        parts.append(f"<li>{_esc(item)}</li>")
    parts.append("</ul>")
    parts.append("<h2>Next step</h2>")
    parts.append(f"<p>{_esc(report.next_step)}</p>")
    parts.append("</body></html>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    """Define every input the script accepts."""
    parser = argparse.ArgumentParser(
        description=(
            "Read finished Kitaru model-swap runs and write "
            "kitaru-model-swap-report.md and kitaru-model-swap-report.html. "
            "The script only reads Kitaru. It never creates, changes, or deletes "
            "anything there."
        )
    )
    parser.add_argument(
        "--run-file",
        default="kitaru-model-swap-run.json",
        help=(
            "Path to the JSON run file written before the experiments start. "
            "Default: kitaru-model-swap-run.json. Required fields: agent, "
            "agent_version, current_model, cohort_version_id, priorities, "
            "rule_checks (evaluator@version), builtin_checks.cost, "
            "builtin_checks.latency, builtin_checks.tool_health, tool_policy, "
            "thresholds.noise_sessions, thresholds.clearly_worse_ratio, "
            "thresholds.too_easy_pass_rate, and candidates[].model, source, "
            "run_id, floor. Optional: path (A or B, default A), "
            "candidates[].agent_version (required when path is B), "
            "candidates[].list_price_per_1m.input, "
            "candidates[].list_price_per_1m.output, and group_by "
            "(name, external_id, or tag:<prefix>)."
        ),
    )
    parser.add_argument(
        "--kitaru-cmd",
        default="kitaru",
        help=(
            "Command used to call the Kitaru CLI, split on spaces. "
            "Default: kitaru. Pass .venv/bin/kitaru, 'uv run kitaru', or "
            "'poetry run kitaru' when kitaru is not on PATH. "
            "Every call uses --output json and sets "
            "KITARU_ACTIVE_SKILL=kitaru-model-swap."
        ),
    )
    parser.add_argument(
        "--output-dir",
        default=".",
        help=(
            "Directory for kitaru-model-swap-report.md and "
            "kitaru-model-swap-report.html. Default: the current directory."
        ),
    )
    parser.epilog = (
        "Kitaru row shapes are documented in references/report-script.md. "
        "The script calls replay list, evaluation list, and session get only."
    )
    return parser


def _print_summary(report: ReportModel) -> None:
    """Print the verdict table. The markdown writer lands in the next step."""
    print("model\tpass rate\tnet regressions\tcost per passed task\tverdict")
    for row in report.rows:
        net = "n/a" if row.net_regressions is None else _signed(row.net_regressions)
        verdict = "n/a" if row.current else ("floor" if row.floor else row.verdict)
        cost = _cost_phrase(row)
        multiple = ""
        if not row.current and not row.floor and row.cost_per_passed is not None:
            ratio = _cost_ratio(row, report.rows[0])
            if ratio is not None:
                multiple = f", {_format_ratio(ratio)}"
        print(f"{row.short_name}\t{row.passed}/{row.scored}\t{net}\t{cost}{multiple}\t{verdict}")
    print(report.floor_text)
    print(report.next_step)


def main(argv: list[str] | None = None) -> None:
    """Load the runs, compute the report, and write both files."""
    args = build_parser().parse_args(argv)
    try:
        spec = load_run_file(Path(args.run_file))
        loaded = load_kitaru(KitaruClient(args.kitaru_cmd), spec)
        report = compute_report(spec, loaded)
        output_dir = Path(args.output_dir)
        markdown_path = output_dir / "kitaru-model-swap-report.md"
        html_path = output_dir / "kitaru-model-swap-report.html"
        write_markdown(markdown_path, spec, report)
        write_html(html_path, spec, report)
    except ReportError as exc:
        fail(str(exc))
    print(f"wrote {markdown_path}")
    print(f"wrote {html_path}")
    _print_summary(report)


if __name__ == "__main__":
    main()
