---
name: kitaru-model-swap
description: Test model suggestions on an agent's recorded Kitaru sessions and report which ones hold up and what they cost. Use when the user asks which model to use, whether a cheaper or open-weights model would work, whether a recommendation holds up, or to compare two or more models on their agent.
---

# Kitaru Model Swap

Public benchmarks give you a shortlist. Your own evals give you the answer.

Test suggestions on the user's own agent and write a markdown report. The user decides whether to switch. Do not tell them to ship a model.

This skill stands alone. Do not require another Kitaru skill, and do not send the user to the Kitaru UI to finish.

## Rules for the whole run

- Prefix every `kitaru` command with `KITARU_ACTIVE_SKILL=kitaru-model-swap`.
- Before you rely on a flag, run `kitaru schema` for that command, or `kitaru <command> --help`. If the installed CLI disagrees with this skill, follow the CLI.
- Stay neutral about where a suggestion came from. Test it. Do not comment on the source.
- Write every model as the provider's own model id. A gateway id, such as an OpenRouter id, does not go in the override. If you cannot tell which id the agent's framework sends to that provider, ask the user.
- Test at most four candidate models. One of them is a cheap floor model, unless no available model is meaningfully cheaper than the current one.
- Get one approval before any paid run. A read-only tool with no outside effects can run live inside that approval. A tool that sends, writes, pays, or calls an external service needs its own approval.
- Check that a key is present by testing that the variable is non-empty, or that a Kitaru connection exists. Never print a secret, a prefix, or a length. A key in this shell does not mean a worker that is already running can see it.
- Score every model, including the current one, with the same checks on the same sessions.
- Build every list of sessions or queries, in messages, the run file, and the report, from the actual session ids and their metadata. Never retype one.

## 1. Getting started

Before installing Kitaru or registering anything, confirm this folder is the one the replays will run from. `.env` has to be readable, not a cloud-sync placeholder, and the data files the agent and the checks need have to be present. If files are missing or unreadable, or another copy of the repo seems to exist, stop and ask which folder to use. Never silently read secrets or data from a different folder. Suggest working on a new branch before any install or code change.

Check which case this is before asking. Look for `kitaru` on `PATH` and in the project's own environment: a `.venv/` or `venv/` folder, `uv run`, or `poetry run`. If you find a project environment, use it for every `kitaru` command in this run, and tell the user which one. When a `kitaru` command exists, run `kitaru status`. When status is connected and the user named an agent, page `kitaru session list --agent AGENT` until you know whether that agent has sessions. When they did not name one, run `kitaru agent list`. Read the repo for a tracing provider: Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix.

If those checks do not settle the case, ask which of the three the user is in.

If Kitaru's own skills are already installed, this skill should be invoked by name (`/kitaru-model-swap`) so the agent follows it. Those skills include `kitaru-replay-experiment`, whose rules conflict with this skill mid-run.

### Case 1. Already on Kitaru

The CLI is connected and this agent has sessions recorded by a Kitaru adapter. This is path A. Continue with section 2. Do not register an agent or import traces.

If `kitaru status` reaches the server but says the credential was rejected or expired, tell the user to run `kitaru login` themselves, in their own terminal, because it opens an interactive browser sign-in. Then wait. Never try to sign in for them. When they say they have signed in, run `kitaru status` again.

### Case 2. Traces in another system, and no Kitaru yet

The traces are in Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix. Follow `references/importer-path.md` for the import flags. This becomes path B.

The installer downloads and runs a script. Show this command and ask before running it. Run it in the agent's repository. Do not copy the install steps into the conversation. Follow the installer and https://docs.zenml.io/kitaru/getting-started/installation. Pass `--no-skills`. Without that flag the installer installs Kitaru's own skills globally, including `kitaru-replay-experiment`, whose rules conflict with this skill mid-run. Tell the user they can add Kitaru's skills later with `npx skills add zenml-io/kitaru-skills`.

```bash
curl -fsSL https://kitaru.ai/install | bash -s -- --no-skills
```

After it finishes, list the files it added or changed, and say what each is for. `pyproject.toml` and `uv.lock` are Kitaru in the project's environment. `.cursor/mcp.json` is Kitaru's MCP server for Cursor. Claude Code gets `.mcp.json` for the same reason. Pass `--no-mcp` as well when the user does not want that MCP server. `--no-skills` already skipped Kitaru's own skills.

Inside that project, later commands are `uv run kitaru`. Let the user choose a server, then they run the login themselves. It is an interactive sign-in. Never sign in for them. Say that importing copies their real traces into Kitaru, and that those traces may contain customer data. Local keeps that copy on their machine.

- Local: `uv run kitaru login --local`. Free and open source. Needs Docker or Podman. The imported traces stay on this machine.
- Managed cloud: `uv run kitaru login`. 14-day trial, no credit card. The imported traces are stored in the managed workspace.

Wait until they say they have signed in, then run `kitaru status` again.

Import a recent sample of their traces. Aim for 30–50 traces that cover the agent's normal work and some hard cases. Start a worker (`kitaru worker start`) in this folder. Register the agent when it does not exist yet (`kitaru agent register AGENT`, with no command). Then import. Replace the importer name for LangSmith, Braintrust, Logfire, or Phoenix. When the import finishes, stop the worker process this skill started. There is no `kitaru worker stop`. Never stop a worker this skill did not start.

Before importing, check which project the workspace's default connection reads. Run `kitaru connection list` and `kitaru connection get` on the provider's default, and compare its host or project with the project in this folder's `.env`. Do not print secret values. When they match, import with that default. When they differ, or there is no default, explain that and ask before creating a connection. Say that a new connection stores the user's tracing credentials in the Kitaru workspace. Name it clearly, for example after the project, and do not pass `--default`, so the existing default stays as it is. Pass the connection you were told to use with `--connection`.

```bash
kitaru session import \
  --importer kitaru/langfuse@latest \
  --agent AGENT@latest \
  --since 7d \
  --max-sessions 50 \
  --tag imported-baseline \
  --wait
```

Page `kitaru session list --agent AGENT --origin imported`. Any session or query list you show comes from those ids and their metadata. Do not retype it. A multi-turn conversation should be one session. When each turn landed as its own session, import again with `--join-on` set to the JSON Pointer for the conversation id. The pointer starts with `/`. Phoenix imports one session per trace, and its importer has no `--join-on`.

Then check which model each imported session actually used. The model is on each `llm_call` node from `kitaru session nodes SESSION`. Payloads are unnecessary. `model` and `model_provider` are already set. Keep a session only when those match the current model. Drop the rest, including a session with no model. Tell the user how many were dropped. The cohort in section 4 is the sessions you kept.

Then continue with path B, the section after "Understand the agent". The shortlist, the cohort, and the checks in sections 3, 4, and 5 still apply.

### Case 3. No traces anywhere

This skill needs existing traces, from Kitaru or from Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix. Send the user to https://docs.zenml.io/kitaru and stop.

## 2. Understand the agent

1. Read what the agent does from the repo and from `kitaru agent get AGENT`. Ask only for what those do not already say.
2. Read `kitaru agent version get AGENT@VERSION`. Note the current model, the framework, and the run spec.
3. Ask which two of cost, speed, and quality matter most.

Use path B, the next section, when `run_spec.runtime_capabilities.overrides` is false, or when this agent's sessions are imports. That includes agents imported from Langfuse, Braintrust, LangSmith, Logfire, or Arize Phoenix.

Stop on path A in these cases:

- The version has no run spec, so a worker has no command to start. Stop.
- `run_spec.runtime_capabilities.tool_policies` is false. The history policy below would not stick, and the server default can call live tools. Stop. A live run needs its own approval and a safe test setup, which is a different pass.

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

## 3. Make a shortlist

A pasted Pydantic selector result, a leaderboard, an article, or the user's own picks all count. Record each model's source in the user's words, and the input and output price per million tokens when the source lists them. Do not fetch those pages unless the user asks you to.

When the user has no suggestions yet, help them get some. Do not stop.

1. Write a short description of the agent from its code: what it does, its tools, who uses it, how often, and its current model. Pull out its system prompt. When the code does not say who uses it or how often, ask. Show the description and the system prompt together in one copy-ready block.
2. Give them https://pydantic.dev/models/select and say plainly: "This sends your agent's description and system prompt to Pydantic. Only paste it if you're OK with that." Suggest running it twice, once on "Balanced" and once on "Cheapest that works". Never open or fill the page yourself.
3. Ask them to paste the results back, including the listed prices. Record the source and the list price for each model.
4. Keep up to three suggestions. If they offer more, ask which three to test this pass.
5. After the availability check below, compare list prices with the current model. If no available model is meaningfully cheaper, say so and skip the floor. Tell the user the "too easy" check cannot run without one. Otherwise add one cheap floor model from a provider the worker can already call. Prefer the same provider as the current model. If you are not sure which current id is the cheap one, ask the user to name it. Its source is "cheap floor". If a suggestion is already that cheap model, use it as the floor and do not add another.
6. Drop a suggestion that is the current model. Tell the user you left it out because it is the model already in use.
7. Translate every remaining id to the provider's own model id.
8. Before the shortlist is final, and before any path B registration or dry run, check that each model exists for the user's account. Listing the models their provider API key can reach also proves the key works. Use the key from the environment, and do not print it. For OpenAI, include the HTTP status:

```bash
curl -sS -w "\n%{http_code}" https://api.openai.com/v1/models -H "Authorization: Bearer $OPENAI_API_KEY"
```

Use that provider's models list the same way for any other provider. A 401 or 403 means the key is invalid or expired. Say "your PROVIDER API key is invalid or expired", with the provider's name, and ask the user to update it in `.env` themselves. Do not ask them to paste the key into chat. Drop or flag any suggested model that is not in the list, and tell the user which. If the list request fails for another reason, say so and leave the models in place until the user decides.
9. Show the shortlist, with sources, and let the user edit it. Continue with their edited list. Four candidates is still the maximum.
10. For each provider on the shortlist, check that the worker has a key. If a key is missing, ask the user to add it and restart the worker, then stop before any paid run. In the same environment the worker uses, check that the agent's framework has the package it needs for each candidate's provider. For example, a LangChain agent needs `langchain-google-genai` to swap to a Gemini model, and `langchain-anthropic` for a Claude model. If one is missing, tell the user which package to install, and drop that candidate or wait. A missing package makes every replay of that model fail.

## 4. Check sessions and pin a cohort

1. Page `kitaru session list --agent AGENT`. On path B, use the imported sessions kept after the current-model check in getting started.
2. Prefer 30 or more completed sessions. Under 15, tell the user this can only be a first look. Repeat that in the confirmation and in the report.
3. Read enough sessions to find hard cases: tool errors, empty or failed answers, long tool sequences, and any session the user names. Include those, and say why each one is a hard case.
4. Look through session metadata for a shared conversation, thread, or ticket id. When several sessions are one conversation, keep them together. Remember that id for the report.
5. Write the chosen session ids to a file, one uuid per line.
6. Create the cohort with one selector:

```bash
kitaru cohort create NAME --agent AGENT --sessions-file FILE
```

Use `--tag TAG` when the user already has a tag for this set. `--all` selects every session in the workspace, not only this agent. Use `--all` only when the user wants that and you have checked the sessions belong to this agent. `--tag` also selects across the whole workspace, not only this agent. Check that tagged sessions belong to this agent before using it.

7. When the create command is given a selector, it also creates the first cohort version. Keep that version id. That id is the pin. Pass it to every run.
8. Run `kitaru cohort version create` only when membership changes later. Confirm its flags with `kitaru schema cohort version create`. A version with no added or removed sessions needs `--allow-unchanged`.

## 5. Set up checks

Ask this, in these words: "What does a correct answer look like? Give me 2 or 3 rules."

Every model, including the current one, gets the same checks. The question is whether a candidate is worse or better than what the user has now. No perfect answer key is required.

Always include these built-in checks:

- `kitaru/cost`
- `kitaru/latency`
- `kitaru/tool-health`

Resolve each name to an exact version with `kitaru evaluator list`, and pass that `name@version` into the experiment. An experiment's settings lock once it has a run. If any of the three is missing, say so and stop.

Turn each of the user's rules into one check. Show the rule and the check you chose, and wait for the user to confirm, before you register anything.

**Clear-cut.** The evidence is visible in a tool call or an output field. Use a built-in configured rule first:

- `kitaru/tool-policy`, including numeric limits (`required_tools`, `forbidden_tools`, `max_calls_per_tool`, `numeric_rules`)
- `kitaru/output-contract` (`expected`, `required_paths`, `type_requirements`)
- `kitaru/workflow-conformance` (`expected_tools` plus `mode`: `exact_order`, `in_order`, `contains_all`, or `exact_set`)

Pass parameters with `--evaluator-params 'EVALUATOR@VERSION={"..."}'`. If a parameter is rejected, read `kitaru evaluator get EVALUATOR@VERSION` and `kitaru schema experiment create`.

Write a small Python evaluator only when none of those three can see the evidence. Show the code to the user before you register it. Then:

```bash
kitaru evaluator test PATH --entrypoint FUNCTION
kitaru evaluator register NAME --agent-id AGENT_ID --script PATH --entrypoint FUNCTION
```

`--agent` is the same flag as `--agent-id`. Scope the evaluator to this agent.

**Needs judgment.** Use one LLM judge for all of those rules together. Prefer a judge model from a family that is not on the shortlist. If the only judge you can run is on the shortlist, say so and wait for the user to accept it. Reuse a judge already returned by `kitaru evaluator list` when it can ask these questions. Otherwise register one, and show the questions before you attach them. Confirm the register command with `kitaru schema evaluator register`. A judge sends session content to that provider. Say that in the confirmation, and include it in the cost estimate.

Use the same judge version and the same questions on every candidate, including the current model's baseline scoring.

A check with no evidence for a session gives no result. `passed` stays unset. That is neither a pass nor a fail. Count it separately.

### Choose how each tool runs

Do this before the confirmation. A different model often writes different free-text arguments, so recorded results miss and the replay fails.

1. List the agent's tools from its code.
2. For each tool, decide whether the model writes its arguments as free text (a search query, a SQL query, a URL, a message). If it does, recorded results will almost always miss on a different model.
3. For each such tool, check from the code whether it is read-only with no outside effects (for example, a search over local files or a local index).
   - If it is: propose running that tool live, and only that tool, in the one approval. Use a per-tool policy and keep recorded results for everything else:

```json
{"default": {"type": "history", "scope": "baseline", "on_miss": "fail"}, "tools": {"search": {"type": "passthrough"}}}
```

Explain in plain words why it's safe: "Search only reads local passages and changes nothing." Use the tool's real name, and describe what that tool actually does.

   - If it has outside effects (sends, writes, pays, calls an external service): keep recorded results, and warn the user that many replays may fail as tool misses, which would make the result unclear. Running it live needs a safe test setup and a separate approval.
4. Show the tool policy for each tool in the confirmation in section 6.

## 6. Confirm once

Show the user all of the following, then wait. Do not create an experiment or start a Kitaru run before they approve. On path B the local dry run already happened, and a failed dry run stops you here.

- The question being answered
- The models, their provider model ids, and their sources, including the floor
- The number of sessions, and whether this is a first look
- What each check looks at
- On path A, the tool policy for each tool: which tools replay recorded results, and which read-only tools run live. For each live tool, say in plain words why it is safe. A call that stays on recorded results fails when its arguments differ
- The total work, with cost as an estimate: one replay per session per candidate, plus one scoring of the current model, plus judge calls when a judge is used. Give a dollar figure only from prices the user or the suggestion already supplied. Otherwise give the call counts and say the dollar figure is unknown. Say that Kitaru may not have prices for new models. If a list price was recorded, the report estimates cost from it. If neither a Kitaru cost nor a list price exists, the report shows token counts instead of cost. When list prices are known, also give an estimated dollar total before approval. From the sessions in the cohort, take the current model's median `tokens.input_tokens` and median `tokens.output_tokens`. For each candidate, multiply the session count by that median input divided by 1e6 times the candidate's input price, plus the median output divided by 1e6 times the candidate's output price. Add the candidates. When a judge is used, add its calls the same way if you have its list price, and otherwise add the judge call count and say that part is unknown. Label the total an estimate. It uses the current model's token counts for every candidate
- The limits in the report section below

On path B, the local dry run on the current model has already succeeded. Also show:

- The code changes made: the model variable, and the importer-backed entry point
- The agent version registered for each candidate, and the model that version sets
- That every tool runs live, and why that is safe for each tool
- That each replay creates a new trace in their tracing provider, labeled so they can filter it out of production views, for example a `kitaru-model-swap` tag or a separate environment

One approval covers creating the experiments, starting the runs, and any read-only tool proposed for live use. A tool with outside effects stays on recorded results. Running that tool live needs a separate approval that names the safe test setup. Do not fold it into this yes. On path B every tool runs live, so that separate approval is required when any tool has outside effects, and the run waits for it.

## 7. Run

Do this only after the approval. These commands are path A. Path B uses the experiment commands in the path B section. The worker step below applies to both.

1. Use a worker at concurrency 2. Check `kitaru worker list`. If none is running, start one in the background and leave it up until the runs settle:

```bash
kitaru worker start --concurrency 2
```

If a worker is already running at another concurrency, tell the user and ask before restarting it at 2. On HTTP 429, lower the concurrency. Do not add workers.

Before creating experiments, write `kitaru-model-swap-run.json` in the user's project. Copy `tool_policy` from the confirmation. `list_price_per_1m` is optional, and only when the source gave an input and output price per million tokens. `group_by` is optional: `name`, `external_id`, or `tag:<prefix>`. Leave `run_id` empty until that candidate's run starts, then fill it. `"path"` is `"A"` on this path. Path B sets `"path": "B"` and adds `agent_version` on each candidate.

```json
{
  "path": "A",
  "agent": "AGENT",
  "agent_version": "AGENT@VERSION",
  "current_model": "PROVIDER_MODEL_ID",
  "cohort_version_id": "COHORT_VERSION_ID",
  "priorities": ["quality", "cost"],
  "rule_checks": ["answer_correct@VERSION"],
  "builtin_checks": {
    "cost": "kitaru/cost@VERSION",
    "latency": "kitaru/latency@VERSION",
    "tool_health": "kitaru/tool-health@VERSION"
  },
  "tool_policy": {"default": {"type": "history", "scope": "baseline", "on_miss": "fail"}},
  "thresholds": {"noise_sessions": 2, "clearly_worse_ratio": 1.5, "too_easy_pass_rate": 0.9},
  "candidates": [
    {
      "model": "PROVIDER_MODEL_ID",
      "source": "SOURCE",
      "run_id": "RUN_ID",
      "list_price_per_1m": {"input": 1.0, "output": 5.0},
      "floor": false
    }
  ]
}
```

2. Create one experiment per candidate. Change only the model. Copy the evaluator list, the evaluator params, and the tool policy from the confirmation onto every experiment. When every tool stays on recorded results, use:

```bash
kitaru experiment create NAME \
  --agent AGENT \
  --evaluator EVALUATOR@VERSION \
  --override '{"model": "PROVIDER_MODEL_ID"}' \
  --tool-policy '{"default": {"type": "history", "scope": "baseline", "on_miss": "fail"}}'
```

When the confirmation runs a read-only tool live, pass that per-tool policy instead. Keep recorded results for every other tool. Replace `search` with the tool's real name:

```bash
kitaru experiment create NAME \
  --agent AGENT \
  --evaluator EVALUATOR@VERSION \
  --override '{"model": "PROVIDER_MODEL_ID"}' \
  --tool-policy '{"default": {"type": "history", "scope": "baseline", "on_miss": "fail"}, "tools": {"search": {"type": "passthrough"}}}'
```

Repeat `--evaluator` for each check. Repeat `--evaluator-params` for each configured check. The override fields are `model`, `system_prompt`, `prompt`, and `model_params`. Set `model` only.

Settings lock once the experiment has a run. If the model, the checks, or the tool policy need to change, create a new experiment.

3. Start one run per experiment. Pass the pinned cohort version and the same agent version every time:

```bash
kitaru experiment run start EXPERIMENT \
  --cohort-version ID \
  --agent AGENT@VERSION \
  --baseline-evaluation-mode if_missing
```

`if_missing` scores the current model once and reuses that score for every candidate. When the run starts, write its id into that candidate's `run_id` in `kitaru-model-swap-run.json`.

4. Watch each run until it settles:

```bash
kitaru experiment run watch RUN_ID
```

5. There is no retry command. A rate limit, a timeout, or a worker error can be re-run. Ask first. Those sessions are already in the pinned version. Create a new cohort version that removes every other session, so the new version contains only the infrastructure failures. Keep the new version id, and start a second run in the same experiment with that id. Confirm the flags with `kitaru schema cohort version create`. Leave failures the model caused as they are, including a wrong answer and a token-limit stop. If you cannot tell which kind of failure it is, ask, and do not re-run it while you are unsure.

## 8. Read the results

A run shows failed when any single replay failed. That status is not the model's score.

```bash
kitaru experiment run get RUN_ID --aggregate
```

The aggregate keeps pairs for only the latest 50 replays. Also page every replay, following the cursor until the pages end:

```bash
kitaru replay list --filter '{"field":"experiment_run_id","op":"eq","value":"RUN_ID"}'
```

Each replay has its baseline session, result session, status, and error. Page every check the same way:

```bash
kitaru evaluation list --filter '{"field":"experiment_run_id","op":"eq","value":"RUN_ID"}'
```

A completed replay can still fail a rule.

Count a tool miss when the replay error says there is no history result for a tool. The candidate called that tool with arguments the recording does not have, so the replay failed closed. A tool miss is separate from a wrong answer. If many replays are tool misses, you may suggest a passthrough run against a safe test setup as the next step. It needs its own approval. Do not start it in this pass.

Use the aggregate as a check on your own counts. The report comes from the full replay pages.

## 9. Write the report

From the user's project, run this skill's script. `scripts/build_report.py` is the file in the `scripts` directory beside this file. `KITARU_CMD` is the kitaru command used for the runs, such as `.venv/bin/kitaru`, `uv run kitaru`, or `poetry run kitaru`. If the script is not in the working directory, pass its path and set `--output-dir` to the user's project.

```bash
python scripts/build_report.py --run-file kitaru-model-swap-run.json --kitaru-cmd "KITARU_CMD"
```

It writes two files in the user's project:

- `kitaru-model-swap-report.md` is the source of truth.
- `kitaru-model-swap-report.html` is the same report as one page. It can be printed to PDF, or shared as an artifact.

Tell the user where both files are.

The report follows the shape below. If the script fails, say that it failed and why, then write `kitaru-model-swap-report.md` by hand in that shape.

### Verdicts

One line per suggestion, then one line of evidence. Use one of these, with the source filled in:

- Suggested by SOURCE: holds up on your agent
- Suggested by SOURCE: doesn't hold up on your agent
- Suggested by SOURCE: unclear on your agent

Compare the candidate with the current model on the same sessions and the same checks. Net regressions are the sessions that regressed minus the sessions that improved, on the user's rules, against the current model.

- **holds up:** net regressions ≤ 0, and better or no worse on the two priorities the user named.
- **unclear:** net regressions of 1 or 2. Also unclear when there are fewer than 15 sessions, many checks have no evidence, tool misses make up most failures, the results conflict, or the sessions are too easy under the floor-model rule below.
- **doesn't hold up:** net regressions of 3 or more, or clearly worse on a named priority.

Clearly worse, for the two priorities the user named:

- **Cost:** cost per passed task more than 1.5× the current model's.
- **Speed:** median latency more than 1.5× the comparable baseline. If there is no comparable baseline, speed can't be clearly worse.
- **Quality:** use net regressions, as above.

1.5× is a starting value. Tell the user what threshold was used. Below 1.5×, cost or speed is not clearly worse, and it counts as no worse for the holds-up rule. Quality still uses net regressions.

A difference of 1 or 2 sessions can come from normal variation in model output, so it's reported as unclear rather than as a regression.

The floor is not a suggestion. It has its own section.

### Table

One table. The current model is the first row. The floor is the last row, labeled as the floor.

| Model | Pass rate | Completed / attempted | Failed | Tool misses | Cost per passed task | Input tokens per task | Output tokens per task | List price | Latency | Tool calls | Token-limit stops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

- **Pass rate:** a session fails if any user-rule check failed. It passes only if every user-rule check gave a result and passed. Otherwise (no failures, but at least one check had no evidence) it goes in the no-evidence count, not as a pass. Scored = passed + failed. Show `passed/scored` with the no-evidence count beside it. Cost, latency and tool misses are not part of the pass rate.
- **Completed / attempted:** replays that produced a result session, over replays started.
- **Failed:** replays that failed for a reason other than a tool miss or a token-limit stop.
- **Tool misses:** history misses.
- **Cost per passed task:** the sum of `kitaru/cost` on tasks that passed the user rules, divided by how many passed. Write `n/a` when none passed. If `kitaru/cost` is empty but a list price is known, estimate each passed session's cost as input tokens × input price + output tokens × output price, add them up, and divide by the number passed. Write it as `$X (estimate from list price)`. Use it in the verdict, and say it's an estimate. If neither a Kitaru cost nor a list price exists, write unknown (not priced in Kitaru) and fill the token columns instead.
- **Input tokens per task:** the median input tokens over completed replays, from the session's recorded token counts.
- **Output tokens per task:** the median output tokens over completed replays, from the session's recorded token counts.
- **List price:** fill it from the price recorded on the shortlist, as `$in / $out` per 1M tokens. Write `unknown` when the source did not give one. Do not open a pricing page unless the user asks.
- **Latency:** the median from `kitaru/latency` on completed replays. Say that it is the median. In the current model's row, write its latency as `X s (original recording, not comparable)`. Compare latency only between candidates, since they all ran the same way. If speed is one of the user's two priorities, do not judge it against the recorded baseline. Say a fair comparison needs the current model replayed the same way, and offer that as the next step. It is a paid run, so it needs its own approval.
- **Tool calls:** the median tool-call count on completed replays.
- **Token-limit stops:** replays whose error says the model hit a context or output limit.

### What changed

For each candidate, compare sessions on the user's rules using the same meaning as pass rate. A session improved if it fails on the current model and passes on the candidate, and regressed if the reverse. It stayed unchanged when both sides pass or both sides fail. A session with no evidence on either side goes in the no-evidence count, not in those three. List each regressed session by ticket or conversation id when you have one, otherwise by session id.

### Floor model

The floor gets no verdict. It is not a suggestion. Read it in this order:

- **Too easy** only when both are true: the floor's pass rate is within 2 sessions of the best candidate's, and every model passed at least 90% of its scored sessions. Only then say the sessions may be too easy.
- **Close to the current model:** if the floor's net regressions against the current model are 2 or fewer, and its cost per passed task is clearly lower, say so plainly. For example: "The cheap floor model was within normal variation of your current model on these sessions, at about 6× lower cost per passed task. It may be worth a larger test."
- **Otherwise:** report the floor's pass rate and cost with no conclusion.

### Limits

State the limits that apply to this run:

- The session count, and that under 15 sessions this is a first look
- On path A, a different tool argument fails the replay and counts as a tool miss, because tools replay recorded results
- A check with no evidence is neither a pass nor a fail
- A failed run status means at least one replay failed
- The aggregate pairs only the latest 50 replays; this report uses every replay
- Cost is an estimate, and a missing list price is unknown
- When Kitaru has no price and a list price was recorded, cost is an estimate from that list price. When neither exists, cost is unknown and token counts are shown instead
- On path A, the current model is scored on its original recorded sessions, while candidates run as fresh replays from the same inputs. Some difference can come from that, not from the model
- On path A, replay latency includes worker and agent startup, so it isn't comparable with the original recordings
- On path B, the current model is scored on imported traces from the user's own provider
- On path B, replays ran every tool live
- On path B, replay latency isn't comparable with the imported traces
- The report does not choose a model

## 10. Suggest one next step

Suggest one next step the evidence supports. The user decides whether to take it.

Pick one:

- Add harder sessions and run again, only when the floor-model rule says the sessions are too easy
- Test the floor model on more sessions, when it came out close to the current model at much lower cost
- Replay the current model on the same sessions to measure how much results vary by chance, when several candidates came out unclear. This is one extra paid run and needs its own approval.
- Replay the current model the same way as the candidates, when speed is a priority and its latency is only the original recording. This is a paid run and needs its own approval.
- Re-run only the infrastructure failures, after they approve that second run
- Try passthrough on a safe test setup, when tool misses dominate, and ask for that separate approval
- Stop after the report, when the comparison is complete enough for them to decide

Do not recommend a model. The user decides whether to switch.
