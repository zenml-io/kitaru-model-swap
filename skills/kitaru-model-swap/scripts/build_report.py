#!/usr/bin/env python3
"""Build the Kitaru model-swap report from finished runs.

This file loads the run description and the Kitaru rows the report needs.
Later steps compute the numbers and write the markdown and HTML files.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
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
            )
        )

    group_by = payload.get("group_by")
    if group_by is not None and not isinstance(group_by, str):
        raise ReportError("run file field 'group_by' must be a string")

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
    """Keep the verdict fields. Drop the explanation, which quotes the answer."""
    return {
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
            "run_id, floor. Optional: candidates[].list_price_per_1m.input, "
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


def main(argv: list[str] | None = None) -> None:
    """Load the run file and the Kitaru rows. The report writers come next."""
    args = build_parser().parse_args(argv)
    try:
        spec = load_run_file(Path(args.run_file))
        loaded = load_kitaru(KitaruClient(args.kitaru_cmd), spec)
    except ReportError as exc:
        fail(str(exc))
    replay_count = sum(len(items) for items in loaded.replays.values())
    evaluation_count = sum(len(items) for items in loaded.evaluations.values())
    print(
        f"loaded {len(spec.candidates)} runs, {replay_count} replays, "
        f"{evaluation_count} evaluations, {len(loaded.sessions)} sessions"
    )


if __name__ == "__main__":
    main()
