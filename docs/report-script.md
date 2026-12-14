# Report script data shapes

Maintainer notes for the report script. The skill does not load this file.

Checked against the three Hubble mission-ops runs on 14 Dec 2026, with `hubble-rag-evals/.venv/bin/kitaru --output json`. Every list command is paged with `--size` and `--cursor` until `page.truncated` is false or `page.next_cursor` is null. The aggregate view is not used. It keeps pairs for only the latest 50 replays.

Runs:

| Model | experiment run id |
| --- | --- |
| openai:gpt-6.1-terra | `01a272b7-fdf4-7479-a8e0-066bdb48aabb` |
| openai:gpt-6.1-sol | `01a272b8-0807-75e3-9952-f97ce05b9a02` |
| openai:gpt-6-luna | `01a272b8-12c6-71d4-89b7-3e7151abddab` |

Each run has 15 replays, all `completed`, and 300 evaluation rows (baseline session and result session for every replay).

## CLI envelope

`replay list` and `evaluation list` return:

- `ok`: bool
- `items`: array
- `page.limit`, `page.next_cursor`, `page.truncated`
- `error.kind` and `error.message` when `ok` is false

`session get` returns the session on `item`.

## Replay

Command: `kitaru replay list --filter '{"field":"experiment_run_id","op":"eq","value":"RUN_ID"}'`

Fields the report uses:

| Field | Meaning |
| --- | --- |
| `id` | Replay id |
| `experiment_run_id` | Run that created it |
| `baseline_session_id` | Recorded session for the current model |
| `result_session_id` | Fresh replay. Null when the replay produced no session |
| `status` | `completed` on all 15 Hubble replays in each run |
| `error` | Null when the replay completed. A tool miss contains the text `No history result for tool` |
| `baseline_evaluation_mode` | `if_missing` on these runs |
| `evaluators` | `[{evaluator, version, params, connection_id}]`. Params were `{}` |

`completed / attempted` is replays with a `result_session_id`, over replays returned. These runs are 15/15.

## Evaluation

Command: `kitaru evaluation list --filter '{"field":"experiment_run_id","op":"eq","value":"RUN_ID"}'`

That list contains both the result session and the baseline session. With `if_missing`, the current model's rows are adopted into the run, so a separate lookup is not required when the row is present. Identity of a row is `session_id` + `evaluator_name` + `evaluator_version` + `evaluator_params`.

Fields:

| Field | Meaning |
| --- | --- |
| `session_id` | Baseline or result session |
| `evaluator_name` | `answer_correct`, `citation_grounded`, `abstention`, `kitaru/cost`, `kitaru/latency`, `kitaru/tool-health` |
| `evaluator_version` | Integer. Hubble rule checks are `@6`, `@6`, and `@4`. Built-ins are `@7` |
| `evaluator_params` | Object. `{}` on these runs |
| `name` | Row name inside the evaluator. Not the evaluator name |
| `passed` | `true`, `false`, or `null` |
| `score` | Number or null |
| `value` | Short label or null |
| `data_type` | `float` or `str` |

`explanation` is a short reason on a failed rule row. The report prints it under each regressed session, as `rule check: explanation`. It is not part of the pass rate.

### Pass, fail, not applicable, no evidence

`passed` is the only verdict field. `null` is not always "no evidence".

On the Hubble rule checks, a row that does not apply has `passed: null`, a `value` label, and a `name` ending in `_skipped`. The evaluators return that on purpose:

- `abstention_skipped` / `answerable`: abstention applies only to unanswerable cases
- `answer_correct_skipped` / `unanswerable_or_unknown`: the case is not in the answerable keyword map
- `grounding_skipped` / `unanswerable`: citation grounding does not apply to an abstention case
- the same `*_skipped` names with `no_case_id` or `unknown_case` when the case cannot be resolved

A skipped row is **not applicable**. It is left out of the pass-rate rule. It is not a pass, a fail, or missing evidence.

Any other rule row with `passed: null` is **no evidence**.

`passed: true` is a pass. `passed: false` is a fail, including `citation_grounded` values `ungrounded` and `no_citation`.

`kitaru/cost`, `kitaru/latency`, and `kitaru/tool-health` leave `passed` null because they are measurements, not rule checks. Do not treat them as not applicable or as no evidence for the pass rate.

Built-in rows used as numbers:

| Evaluator | Row `name` | Priced or measured | Missing |
| --- | --- | --- | --- |
| `kitaru/cost` | `cost` | `data_type: float`, `score` is USD | `data_type: str`, `value: "unavailable"`, `score: null` |
| `kitaru/latency` | `latency_seconds` | `score` is seconds | `score` null |
| `kitaru/tool-health` | several descriptive names | `score` counts | not a pass rate |

A session **fails** if any applicable rule check failed. It **passes** only if every applicable rule check passed. Otherwise, when nothing failed but a rule check has no evidence, it is **no evidence**. Not-applicable checks do not block a pass.

Checked against these runs, that rule gives current 9/15, terra 11/15 (net regressions −2), sol 10/15 (net −1), luna 8/15 (net +1).

## Session

Command: `kitaru session get SESSION_ID`

Use `item`. Do not keep `inputs` or `outputs`.

| Field | Meaning |
| --- | --- |
| `tokens.input_tokens` | Total input tokens, summed across the session's LLM calls |
| `tokens.output_tokens` | Total output tokens |
| `tokens.cached_input_tokens` | Included in `input_tokens`. The list-price estimate uses the total, not the uncached remainder |
| `tool_call_count` | Median tool calls come from here, over completed replays |
| `name` | Baseline sessions are `cohort:<case_id>`. Result sessions in this run are null |
| `tags[].name` | Baseline tags include `case-<case_id>`. Result sessions in this run have none |
| `external_id` | Null on these sessions |
| `cost` | USD string or number when the session priced itself, else null. Prefer the `kitaru/cost` row |

Model name is not on the session. It is on each `llm_call` node from `kitaru session nodes SESSION --include-payloads` is unnecessary: without payloads, `model`, `requested_model`, and `model_provider` are already set. Example: `model: gpt-6.1-terra`, `model_provider: openai`. The report uses the model id from the run file, not the node.

Latency for the report is the median of `kitaru/latency` `latency_seconds`, not `ended_at - started_at`. The current model's median on these baselines is 3.839 seconds and is the original recording. Candidate medians are about 28–32 seconds and include worker and process startup.

## Cost check

`kitaru/cost` mean on the 9 passed baseline sessions is 0.00409275.

Sol's `kitaru/cost` mean on its 10 passed result sessions is 0.0167882. Luna's on its 8 is 0.00066435. Terra's result rows are `unavailable`.

Terra's list-price estimate, `input_tokens / 1e6 * input_price + output_tokens / 1e6 * output_price` at $1 / $5, averages 0.007242 on the 11 passed sessions. That is the figure to label as an estimate. Dividing the rounded means gives 1.77× and 4.1× against the current model, and about 6× between the current model and the floor.

## Grouping

Optional run-file field `group_by`:

- `name`: `session.name`
- `external_id`: `session.external_id`
- `tag:<prefix>`: a tag whose name starts with that prefix

Read it from the baseline session first. These recordings keep the case id there (`cohort:` name and `case-` tag). Result sessions often do not.
