# Importer path for a model swap

Checked against the Kitaru docs and source in this checkout. Nothing here was guessed. A line marked **unconfirmed** is a fact the docs and source did not settle.

This is path B: traces already live in Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix, and the agent is not recorded by a native Kitaru adapter. Path A (a native adapter, model swap by override) is unchanged.

## Install

Official installer, run in the agent's repository. It downloads and runs a script. Show it and ask before running it.

```bash
curl -fsSL https://kitaru.ai/install | bash
```

Inside a project the command adds `kitaru[cli,mcp,worker]` with `uv add`, runs `kitaru setup`, and prints the two login commands. Kitaru is not on `PATH` in that project, so later commands are `uv run kitaru ...`. An isolated install (not inside a repository) puts `kitaru` on `PATH`, which is enough to log in and import, and not enough to replay. Replay needs the install inside the agent's repository.

`kitaru doctor` checks the CLI, the server connection, authentication, and the skills. Connection and auth fail until login.

## Login

The user runs this. It is an interactive browser sign-in.

```bash
uv run kitaru login --local
```

Local server. Free and open source. Needs Docker or Podman. Provisions Postgres, waits for `http://localhost:8000`, and selects that server.

```bash
uv run kitaru login
```

Managed cloud. 14-day trial, no credit card. The browser flow selects or creates a workspace.

`kitaru login <url>` is the form for an existing managed or self-hosted workspace. Non-interactive CI uses `KITARU_API_URL` and `KITARU_API_KEY`. That is not the sign-in this skill asks the user to do.

## Import

Built-in importers, registered under `kitaru/`: Langfuse, LangSmith, Braintrust, Logfire, Arize Phoenix, plus MLflow and native JSONL. No importer package to write for those five. The import runs on a worker in the user's environment. Start one first: `kitaru worker start`.

Register the agent before the import. Omit `--command` when the agent only receives traces. Add a command later, on a new version, when replay should run.

```bash
kitaru agent register AGENT
```

API fetch, no export file. Omit the file and pass a window. `--since` and `--until` take an ISO 8601 timestamp or a relative duration (`7d`, `12h`, `30m`). `--tag` requires `--wait`.

```bash
kitaru session import \
  --importer kitaru/langfuse@latest \
  --agent AGENT@latest \
  --since 7d \
  --tag imported-baseline \
  --wait
```

Swap the importer name for the provider:

| Provider | Importer |
| --- | --- |
| Langfuse | `kitaru/langfuse@latest` |
| LangSmith | `kitaru/langsmith@latest` |
| Braintrust | `kitaru/braintrust@latest` |
| Logfire | `kitaru/logfire@latest` |
| Arize Phoenix | `kitaru/phoenix@latest` |

`--max-sessions N` stops the import after it creates that many sessions. `--trace-id` (repeatable) fetches named traces instead of a window. `--params '{"source_instance":"PROJECT"}'` sets the source identity when the fetch does not carry one. Keep that value stable. A file import is the same command with the export path as the first argument and `--media-type application/x-ndjson`.

List what landed:

```bash
kitaru session list --agent AGENT --origin imported
```

Re-importing the same `(imported_from, external_id)` for the same agent skips the existing session. It does not refresh it. Changing `source_instance` or the grouping key creates a second session.

## Grouping (`--join-on`)

A session is one whole run. Many providers emit one trace per turn. Importers group traces by the provider's conversation id, then order them by start time. When that id is missing, each trace becomes its own session. `--join-on` selects a different scalar field. The CLI flag is an RFC 6901 JSON Pointer and must start with `/`. It cannot be combined with `join_on` inside `--params`. A missing, conflicting, object, or array value fails that trace only. Kitaru does not drop it into a fallback session.

```bash
kitaru session import \
  --importer kitaru/langfuse@latest \
  --agent AGENT@latest \
  --since 7d \
  --join-on '/metadata/customer/case_id' \
  --tag imported-baseline \
  --wait
```

| Provider | Default grouping | Pointer root for `--join-on` |
| --- | --- | --- |
| Langfuse | `sessionId`, then `traceId` | Observation records of one trace. Every selected value must agree. Example: `/metadata/customer/case_id` |
| LangSmith | `extra.metadata.thread_id`, then `session_id`, then `conversation_id`, then the same three keys under top-level `metadata`. Otherwise one session per trace | Each trace-root run. Example: `/extra/metadata/thread_id` |
| Braintrust | First present of `session_id`, `sessionId`, `thread_id`, `conversation_id`, `gen_ai.conversation.id` in the root record's metadata. Otherwise one session per trace | Each raw trace-root record. Example: `/metadata/case~1id` |
| Logfire | First present of `attributes.session.id`, `attributes.session_id`, `attributes.conversation_id`, `attributes.thread_id`, `attributes.gen_ai.conversation.id`, `attributes.conversation.id`. Scrubbed values count as absent. Otherwise one session per trace | A JSON Pointer into the trace records. Example: `/attributes/customer.case~1id` |
| Arize Phoenix | One session per trace. `context.trace_id` groups spans inside that trace | Not documented. The Phoenix importer source has no `join_on` |

**Unconfirmed:** what `kitaru session import --join-on` does for Phoenix. The shared CLI accepts the flag for provider imports. The Phoenix guide and importer source do not use it.

Escape `/` as `~1` and `~` as `~0` inside a pointer.

Imported sessions should be assumed to use this envelope for every provider:

```json
{"schema_version": 1, "turns": [{"source_trace_id": "...", "inputs": {}, "outputs": {}}]}
```

Langfuse, LangSmith, Braintrust, and Logfire write that object. Each entry of `turns` is one source trace, in order. `turns[*].inputs` is what that turn handed the agent. The session output is the last turn. Before writing an entrypoint, fetch one imported session and read `item.inputs`:

```bash
kitaru session get SESSION_ID --output json
```

Unwrap `turns[*].inputs` in order. One turn is one agent call. A multi-turn session is several calls, in that order.

## Run spec environment

One agent version per candidate. Same command and working directory. The model variable is that version's environment, not a replay override.

`runtime_capabilities` is not a CLI flag. Direct `--env` builds a run spec whose capabilities stay at the default, both `true`. Setting both `false` requires a version spec. `kitaru agent version register --spec` loads that document alone. Do not combine `--spec` with `--command`, `--env`, or `--display-version`.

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

`--env KEY=VALUE` is the direct form when capabilities can stay at the default. Repeat it for each variable. Secrets are `--secret-id`, not `--env`. The worker injects each secret's keys into the process environment. Versions are server-numbered. `display_version` is the human-readable label. An agent version stores the command, directory, environment, and secrets. It does not snapshot the source tree.

## How replay input reaches the entrypoint

Confirmed from the worker and the task accessor, not from `importer-backed.md`. That page's example passes a literal string into `adapter.run` and does not show a replay.

1. The replay task's inputs are the baseline session's `inputs` (`replay_pipeline.py` sets `AgentTask.inputs` from `baseline.inputs`).
2. The worker starts `run_spec.command` in `run_spec.working_dir`. It does not put the inputs on argv or stdin.
3. It sets `KITARU_TASK_INPUTS` to the JSON of those inputs when the UTF-8 encoding is at most 32768 bytes. Above that, it omits the variable. Large inputs still work: `get_task_inputs()` loads them from the task spec, as the next step says.
4. It always sets `KITARU_TASK_ID`. On a replay it also sets `KITARU_REPLAY_ID`. The child gets `KITARU_API_URL` and a task-scoped `KITARU_API_TOKEN`. The worker's `KITARU_API_KEY` is stripped from the child.
5. `kitaru.task.get_task_inputs()` returns the decoded `KITARU_TASK_INPUTS` when it is set. Otherwise, if `KITARU_TASK_ID` is set, it GETs `/api/v1/tasks/{task_id}/spec` and returns `details.inputs`. That fetch is how inputs above 32768 bytes still reach the entrypoint. Outside a task it returns `None`.
6. `ImporterBackedAdapter.run` does not read that value. It calls the function with the arguments the entrypoint passes. The entrypoint reads `get_task_inputs()` and unwraps `turns[*].inputs` in order. One `adapter.run` wraps the whole conversation. Inside that call, each turn is one agent call, and each turn receives the earlier messages and replies.

`importer-backed.md` shows:

```python
from kitaru_langfuse_importer.adapter import LangfuseAdapter

adapter = LangfuseAdapter()
result = adapter.run(run_agent, "What is an AI agent?")
```

For a replay, the function passed to `adapter.run` walks the turns from `get_task_inputs()`. `run_async` is the async form. The adapter imports the provider trace after the call and records origin `replay` when `KITARU_REPLAY_ID` is set, otherwise `recorded`.

## One `adapter.run` records one session

Confirmed from `ImporterBackedAdapter.run` in `src/kitaru/importer_adapter.py`. Each call opens one provider trace (`open_trace` yields one external id), fetches that trace, and imports it only when the parser yields exactly one session. Any other count raises `SessionImportError` and does not ingest a session. A trace that does not finish in time creates one failed placeholder session. Calling `adapter.run` once per turn records one session per turn.

Langfuse's `open_trace` creates one trace id with `Langfuse.create_trace_id()` and one root observation named `kitaru-run`. Work done inside that context is that trace. A multi-turn replay has to wrap the whole conversation in one `adapter.run`, and inside that call walk the turns in order, feeding each turn the earlier messages and replies.

## What an importer-backed version can and cannot do

Declare both capabilities false, as in the spec above. The adapter cannot intercept model or tool calls.

- No replay overrides. An override on the replay or experiment is rejected with HTTP 422. If one reaches the process anyway, `ImporterBackedAdapter._check_replay` raises `RuntimeError: Importer-backed adapters do not support replay overrides`.
- Passthrough only. Any tool policy other than passthrough is the same 422, and the same `RuntimeError` (`do not support replay tool policies`). Recorded tool results are not served.
- A passthrough replay runs the agent again and records the new run. The provider stays the system of record. The adapter creates a new trace there, then imports it into Kitaru.
- There is no native adapter interception, so a model change is a different run spec environment, which means a different agent version.

## Credentials the worker needs

The worker process itself is logged in (`KITARU_API_URL` and `KITARU_API_KEY`, or `kitaru login`). The agent subprocess does not see that API key.

Model provider keys belong in a secret referenced by `run_spec.secret_ids`, or in the worker environment. They are not `--env` values.

An API import reads the provider from a `--connection`, the provider's default connection, or the worker environment. Without a connection, only a worker started with `--selector kitaru/requires-credentials=PROVIDER` claims the task.

| Provider | Import fetch | Adapter trace fetch (`importer-backed.md`) |
| --- | --- | --- |
| Langfuse | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`). API import and the adapter need Langfuse Python SDK 5 and Langfuse Cloud or self-hosted 4.59.0 or later | The Langfuse client configured in the process |
| LangSmith | `LANGSMITH_API_KEY`, plus `LANGSMITH_ENDPOINT` for a self-hosted instance | `LANGSMITH_API_KEY`, plus `LANGSMITH_ENDPOINT` for a self-hosted instance |
| Braintrust | `BRAINTRUST_API_KEY`, plus `BRAINTRUST_API_URL` for a self-hosted instance | `BRAINTRUST_API_KEY` and the active Braintrust logger |
| Logfire | `LOGFIRE_READ_TOKEN`. The token carries the host | `LOGFIRE_TOKEN` for the SDK and `LOGFIRE_READ_TOKEN` for the fetch |
| Arize Phoenix | `PHOENIX_ENDPOINT` or `PHOENIX_COLLECTOR_ENDPOINT`, `PHOENIX_API_KEY`, and `PHOENIX_PROJECT` | The same three |

Install the adapter extra in the agent's environment, for example `uv add "kitaru-langfuse-importer[adapter]"`. The entry points are `kitaru_langfuse_importer.adapter.LangfuseAdapter`, `kitaru_braintrust_importer.adapter.BraintrustAdapter`, `kitaru_langsmith_importer.adapter.LangSmithAdapter`, `kitaru_logfire_importer.adapter.LogfireAdapter`, and `kitaru_phoenix_importer.adapter.PhoenixAdapter`.
