# Kitaru Model Swap

Public benchmarks give you a shortlist. Your own evals give you the answer.

This skill takes model suggestions from anywhere and tests them on traces you already have. It writes a report saying which suggestions hold up and what they really cost. You decide whether to switch.

## Who it's for

- You already record this agent in Kitaru. The skill swaps the model with an override and scores the replays against those sessions. This path has been tested end to end.
- Your traces are in Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix. The skill installs Kitaru, imports a sample of those traces, and swaps the model through the agent's configuration. This path is early: tested up to the dry run; full runs not yet verified. Keep this line updated when that changes.

This skill needs existing traces, from Kitaru or from one of those providers. An agent with no traces yet is outside this skill. Start at https://docs.zenml.io/kitaru.

## Requirements

Existing traces of your agent, in Kitaru or in Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix.

## Install

```bash
npx skills add zenml-io/kitaru-model-swap
```

The installer detects the coding agents on this machine and asks which ones to install for. To pick one, pass `-a`. Add `-g` to install for every project on this machine. The default is the current project.

```bash
npx skills add zenml-io/kitaru-model-swap -a cursor
npx skills add zenml-io/kitaru-model-swap -a claude-code
npx skills add zenml-io/kitaru-model-swap -a codex
```

| Tool | Project | Every project (`-g`) |
| --- | --- | --- |
| Cursor | `.agents/skills/` | `~/.cursor/skills/` |
| Claude Code | `.claude/skills/` | `~/.claude/skills/` |
| Codex | `.agents/skills/` | `~/.agents/skills/` |

Those paths are the skills CLI agent table ([agents.md](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)). This README was not checked by running the installer. **Unverified:** which agents the installer picks on its own, and whether today's installer symlinks or copies. The CLI README at v1.5.16 documents `--copy` to force a copy.

Cursor's Agents Window reads both `.agents/skills/` and `.cursor/skills/`, and both `~/.agents/skills/` and `~/.cursor/skills/` ([Agent skills](https://cursor.com/docs/context/skills)). A project install for Cursor lands in `.agents/skills/`, which that window reads. If the skill does not appear, copy or symlink the installed `kitaru-model-swap` folder into `.cursor/skills/kitaru-model-swap`.

Claude Code reads `.claude/skills/` and `~/.claude/skills/`, including symlinked skill folders ([skills](https://code.claude.com/docs/en/skills)). Codex reads `.agents/skills/` from the working directory up to the repo root, and `~/.agents/skills/`, and it follows symlinks ([Build skills](https://developers.openai.com/codex/skills)).

## Example prompts

- "Is there a cheaper model that works as well for my agent?"
- "Pydantic suggested these models for my agent. Do they hold up?"
- "Already ran experiments? Ask for a report on your existing runs."

## Docs

https://docs.zenml.io/kitaru
