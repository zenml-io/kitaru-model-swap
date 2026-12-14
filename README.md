# Kitaru Model Swap

Public benchmarks give you a shortlist. Your own evals give you the answer.

This skill takes model suggestions from anywhere and tests them on traces you already have. It writes a report saying which suggestions hold up and what they really cost. You decide whether to switch.

## Who it's for

- You already record this agent in Kitaru. The skill swaps the model with an override and scores the replays against those sessions.
- Your traces are in Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix. The skill installs Kitaru, imports a sample of those traces, and swaps the model through the agent's configuration.

This skill needs existing traces, from Kitaru or from one of those providers. An agent with no traces yet is outside this skill. Start at https://docs.zenml.io/kitaru.

## Requirements

Existing traces of your agent, in Kitaru or in Langfuse, LangSmith, Braintrust, Logfire, or Arize Phoenix.

## Install

```bash
npx skills add zenml-io/kitaru-model-swap
```

## Example prompts

- "Is there a cheaper model that works as well for my agent?"
- "Pydantic suggested these models for my agent. Do they hold up?"

## Docs

https://docs.zenml.io/kitaru
