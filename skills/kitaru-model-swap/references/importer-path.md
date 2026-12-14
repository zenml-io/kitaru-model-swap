# Importer path for a model swap

Facts this skill relies on. Install and login are in [installation](https://docs.zenml.io/kitaru/getting-started/installation). The skill runs that installer with `--no-skills`. Importing traces is in [import your traces](https://docs.zenml.io/kitaru/getting-started/import-your-traces) and [importing sessions](https://docs.zenml.io/kitaru/guides/importing-sessions). The adapter contract is [importer-backed adapters](https://docs.zenml.io/kitaru/adapters/importer-backed).

Provider guides:

- [Langfuse](https://docs.zenml.io/kitaru/guides/import-langfuse-traces)
- [LangSmith](https://docs.zenml.io/kitaru/guides/import-langsmith-traces)
- [Braintrust](https://docs.zenml.io/kitaru/guides/import-braintrust-traces)
- [Logfire](https://docs.zenml.io/kitaru/guides/import-logfire-traces)
- [Arize Phoenix](https://docs.zenml.io/kitaru/guides/import-phoenix-traces)

## Import flags

Start a worker in this folder first. Register the agent with no `--command` when it only receives traces. `--since` and `--until` take an ISO 8601 timestamp or a relative duration (`7d`, `12h`, `30m`). `--tag` requires `--wait`.

```bash
kitaru session import \
  --importer kitaru/langfuse@latest \
  --agent AGENT@latest \
  --since 7d \
  --tag imported-baseline \
  --wait
```

| Provider | Importer |
| --- | --- |
| Langfuse | `kitaru/langfuse@latest` |
| LangSmith | `kitaru/langsmith@latest` |
| Braintrust | `kitaru/braintrust@latest` |
| Logfire | `kitaru/logfire@latest` |
| Arize Phoenix | `kitaru/phoenix@latest` |

`--max-sessions N` stops after that many sessions. `--trace-id` (repeatable) fetches named traces. `--params '{"source_instance":"PROJECT"}'` sets the source identity when the fetch does not carry one. Keep it stable. A file import adds the export path and `--media-type application/x-ndjson`. Pass `--connection NAME` when the workspace default is a different project.

List what landed with `kitaru session list --agent AGENT --origin imported`. Re-importing the same `(imported_from, external_id)` for the same agent skips the existing session. Changing `source_instance` or the grouping key creates a second session.

## Grouping (`--join-on`)

`--join-on` is an RFC 6901 JSON Pointer and must start with `/`. It cannot be combined with `join_on` inside `--params`. Escape `/` as `~1` and `~` as `~0`.

| Provider | Default grouping | Pointer root |
| --- | --- | --- |
| Langfuse | `sessionId`, then `traceId` | Observation records. Example: `/metadata/customer/case_id` |
| LangSmith | `extra.metadata.thread_id`, then `session_id`, then `conversation_id`, then the same keys under `metadata`. Otherwise one session per trace | Trace-root run. Example: `/extra/metadata/thread_id` |
| Braintrust | First of `session_id`, `sessionId`, `thread_id`, `conversation_id`, `gen_ai.conversation.id` in the root record's metadata. Otherwise one session per trace | Trace-root record. Example: `/metadata/case~1id` |
| Logfire | First of `attributes.session.id`, `attributes.session_id`, `attributes.conversation_id`, `attributes.thread_id`, `attributes.gen_ai.conversation.id`, `attributes.conversation.id`. Scrubbed values count as absent | Trace records. Example: `/attributes/customer.case~1id` |
| Arize Phoenix | One session per trace | **Unconfirmed.** The Phoenix importer source has no `join_on`. The shared CLI accepts the flag. Do not pass it for Phoenix. |

## Session inputs

Imported sessions should be assumed to use this envelope for every provider. Langfuse, LangSmith, Braintrust, and Logfire write it.

```json
{"schema_version": 1, "turns": [{"source_trace_id": "...", "inputs": {}, "outputs": {}}]}
```

`turns[*].inputs` is what that turn handed the agent, in order. The session output is the last turn. Read one real session with `kitaru session get SESSION_ID --output json` before writing the entrypoint.

## Run spec

`runtime_capabilities` is not a CLI flag. `--env` leaves both capabilities at the default `true`. Setting both `false` requires a version spec. Do not combine `--spec` with `--command`, `--env`, or `--display-version`. The model name goes in `display_version` inside the spec. Secrets are `run_spec.secret_ids` (`--secret-id`), not `--env`. Versions are server-numbered. A version stores the command, directory, environment, and secrets. It does not snapshot the source tree.

```yaml
display_version: openai:gpt-6.1-terra
run_spec:
  command: python agent.py
  working_dir: .
  env:
    OPENAI_MODEL: openai:gpt-6.1-terra
  runtime_capabilities:
    overrides: false
    tool_policies: false
```

```bash
kitaru agent version register AGENT --spec version.yaml
```

## How replay input reaches the entrypoint

Confirmed from the worker and `kitaru.task.get_task_inputs()`, not from the hardcoded prompt in the importer-backed docs.

The replay task's inputs are the baseline session's `inputs`. The worker does not put them on argv or stdin. It sets `KITARU_TASK_INPUTS` when the JSON is at most 32768 bytes, and always sets `KITARU_TASK_ID`. Above that size it omits `KITARU_TASK_INPUTS`, and `get_task_inputs()` loads `details.inputs` from `GET /api/v1/tasks/{task_id}/spec`, so large inputs still work. On a replay it also sets `KITARU_REPLAY_ID`. The child gets `KITARU_API_URL` and a task-scoped `KITARU_API_TOKEN`. The worker's `KITARU_API_KEY` is stripped. Outside a task, `get_task_inputs()` returns `None`.

`adapter.run` does not read that value. The entrypoint passes `get_task_inputs()` in. `run_async` is the async form. Origin is `replay` when `KITARU_REPLAY_ID` is set, otherwise `recorded`.

## One `adapter.run` records one session

Confirmed from `ImporterBackedAdapter.run`. Each call opens one provider trace, fetches it, and imports it only when the parser yields exactly one session. Any other count raises `SessionImportError`. A trace that does not finish in time creates one failed placeholder session. Calling `adapter.run` once per turn records one session per turn.

Langfuse's `open_trace` creates one trace id and one root observation named `kitaru-run`. A multi-turn replay wraps the whole conversation in one `adapter.run` and, inside that call, walks the turns in order, feeding each turn the earlier messages and replies.

An importer-backed version cannot take overrides or a non-passthrough tool policy. Both are HTTP 422 at create time, and `RuntimeError` if they reach the process. Recorded tool results are not served. Every tool runs live, and the new provider trace is then imported.

## Credentials the worker needs

The worker is logged in. The agent subprocess does not see `KITARU_API_KEY`. Model provider keys belong in a secret or the worker environment, not in `--env`.

An API import reads the provider from `--connection`, the provider's default connection, or the worker environment. Without a connection, only a worker started with `--selector kitaru/requires-credentials=PROVIDER` claims the task.

| Provider | Import fetch | Adapter trace fetch |
| --- | --- | --- |
| Langfuse | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`). SDK 5, and Langfuse Cloud or self-hosted 4.59.0 or later | The Langfuse client configured in the process |
| LangSmith | `LANGSMITH_API_KEY`, plus `LANGSMITH_ENDPOINT` for a self-hosted instance | `LANGSMITH_API_KEY`, plus `LANGSMITH_ENDPOINT` when self-hosted |
| Braintrust | `BRAINTRUST_API_KEY`, plus `BRAINTRUST_API_URL` for a self-hosted instance | `BRAINTRUST_API_KEY` and the active Braintrust logger |
| Logfire | `LOGFIRE_READ_TOKEN`. The token carries the host | `LOGFIRE_TOKEN` and `LOGFIRE_READ_TOKEN` |
| Arize Phoenix | `PHOENIX_ENDPOINT` or `PHOENIX_COLLECTOR_ENDPOINT`, `PHOENIX_API_KEY`, and `PHOENIX_PROJECT` | The same three |

Install the adapter extra in the agent's environment, for example `uv add "kitaru-langfuse-importer[adapter]"`. The classes are `LangfuseAdapter`, `LangSmithAdapter`, `BraintrustAdapter`, `LogfireAdapter`, and `PhoenixAdapter` in each package's `adapter` module (`kitaru_langfuse_importer.adapter.LangfuseAdapter`, and the same pattern for the others).
