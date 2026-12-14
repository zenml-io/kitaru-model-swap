Follow this when SKILL.md says the agent is on path B. Sections 3, 4, and 5 of the skill still apply. The experiment commands in section 7 are path A.

## Path B. Swap the model through configuration

Use this when section 2 sent you here. Sections 3, 4, and 5 still apply. The experiment commands in section 7 are path A. On this path the model changes through the run spec environment, one agent version per candidate. The exact flags and the input path are in `references/importer-path.md`.

1. Find where the model is set. Look for an environment variable or config value, for example `OPENAI_MODEL`. When the model is hardcoded, propose the smallest change that reads it from an environment variable and keeps today's value as the default. Show the change and ask before editing.

2. Make the agent runnable by a Kitaru worker. Install that provider's importer adapter in the agent's environment, for example `uv add "kitaru-langfuse-importer[adapter]"`. The package and class for each provider are in `references/importer-path.md`. Keep the user's existing tracing.

Before writing the entrypoint wrapper, fetch one imported session and show the user its inputs:

```bash
kitaru session get SESSION_ID --output json
```

Imported sessions should be assumed to use the envelope in `references/importer-path.md`: `{"schema_version": 1, "turns": [{"source_trace_id", "inputs", "outputs"}, ...]}`. Unwrap `turns[*].inputs` in order. Count how many imported sessions have more than one turn, and tell the user. One `adapter.run` records one session, as `references/importer-path.md` describes. A single-turn session is one agent call inside that one call. A multi-turn session keeps the conversation going: each turn receives the earlier messages and replies, and the whole conversation is one `adapter.run`, so one replay records one session.

The worker does not put the baseline input on argv or stdin. The entrypoint calls `kitaru.task.get_task_inputs()`. When the inputs JSON is above 32768 bytes, the worker omits `KITARU_TASK_INPUTS` and `get_task_inputs()` fetches the task spec from the server, so large inputs still work.

Adapt `references/importer-entrypoint.py`. Don't write the entrypoint from scratch. Change the parts marked AGENT-SPECIFIC: the provider adapter, building the agent, and turning one turn plus the earlier messages and replies into one call. Show the change and ask before editing. `run_async` is the async form.

3. Before registering a version, list the models the provider key can reach, as in section 3. Do that again before the dry run. A 401 or 403 means the key is invalid or expired. Say "your PROVIDER API key is invalid or expired", with the provider's name, and ask the user to update it in `.env` themselves. Do not ask them to paste the key into chat. Do not register or dry-run until that list succeeds.

Register one agent version per candidate. Same command and working directory. Each version sets the model variable in its run spec environment. `runtime_capabilities` is not a CLI flag, and `--env` leaves both capabilities at the default `true`. Write a version spec. Do not combine `--spec` with `--command`, `--env`, or `--display-version`. The model name goes in `display_version` inside the spec.

```yaml
display_version: PROVIDER_MODEL_ID
run_spec:
  command: python agent.py
  working_dir: .
  env:
    OPENAI_MODEL: PROVIDER_MODEL_ID
  runtime_capabilities:
    overrides: false
    tool_policies: false
```

```bash
kitaru agent version register AGENT --spec version.yaml
```

Register again for each candidate, with that candidate's model in `display_version` and in the environment. Versions are server-numbered. Keep each `AGENT@VERSION` for the run file and the experiment start.

4. Every tool runs live. Kitaru cannot serve recorded tool results on this path. Check every tool in the code, not by its name. A tool that only reads, computes, or writes to memory in the process is fine. When any tool sends, writes to an outside system, pays, or calls an outside service, stop and explain. Path B needs a safe test setup for that tool, for example sandbox credentials. That is the user's call, with a separate approval. Also tell the user that each replay creates a new trace in their tracing provider.

5. Dry-run the wrapped entrypoint once, locally, before the confirmation in section 6. Use the current model only. Take the inputs object from the imported session you already fetched, and run the agent's command with that JSON:

```bash
KITARU_TASK_ID=dry-run \
KITARU_TASK_INPUTS='SESSION_INPUTS_JSON' \
python agent.py
```

`KITARU_TASK_ID` can be any value. `KITARU_TASK_INPUTS` is that session's inputs JSON, the envelope included. Use the real command in place of `python agent.py`. Check that each agent call receives the real request text from `turns[*].inputs`, in order, and that the run finishes. Show the user the result. This is one local run. It does not start a Kitaru experiment. When a tool has outside effects, wait for the safe test setup before this run too. If the dry run fails, fix the wrapper before any paid run.

6. Before the run, label the replay traces in the user's tracing provider so they can filter them out of production views. Use a `kitaru-model-swap` tag, or a separate environment, through the tagging or environment the agent already uses. Tell the user which label you will set. Show any code change and ask before editing.

Create one experiment per candidate. No override. Tool policy is passthrough. Copy the evaluator list and evaluator params from the checks in section 5.

```bash
kitaru experiment create NAME \
  --agent AGENT \
  --evaluator EVALUATOR@VERSION \
  --tool-policy '{"default": {"type": "passthrough"}}'
```

Repeat `--evaluator` for each check. Repeat `--evaluator-params` for each configured check. Do not pass `--override`. Do not use the history policy from section 7.

Start each run with that candidate's agent version and the shared cohort version. The worker step in section 7 applies: concurrency 2. Before starting those runs, run `kitaru worker list`. If any worker is running that this skill did not start in this folder, tell the user and ask them to stop it, or to confirm it runs from this folder. Never stop a worker this skill did not start. A worker takes any job the workspace hands out, so a leftover worker can run replays from the wrong folder. After the runs settle, stop the replay worker process this skill started.

```bash
kitaru experiment run start EXPERIMENT \
  --cohort-version ID \
  --agent AGENT@VERSION \
  --baseline-evaluation-mode if_missing
```

`if_missing` scores the current model once, on the imported sessions, and reuses that score. When the run starts, write its id into that candidate's `run_id`.

Write `kitaru-model-swap-run.json` as in section 7, with `"path": "B"`. Each candidate also has `"agent_version"` set to the version registered for that model.

7. The worker needs the model provider's API key for each candidate, and the tracing provider's credentials so the adapter can fetch the new trace. The table is in `references/importer-path.md`. Model keys go in a secret referenced by `run_spec.secret_ids`, or in the worker environment. They are not plain environment values in the spec.

