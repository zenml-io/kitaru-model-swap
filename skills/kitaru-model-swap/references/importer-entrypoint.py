"""Path B entrypoint. Adapt this file. Do not write a new wrapper from scratch.

One adapter.run records one Kitaru session. A single-turn session is one
agent call inside that run. A multi-turn session walks every turn inside
the same run, and each turn sees the earlier messages and replies.

AGENT-SPECIFIC parts are marked. Everything else is the Kitaru wrapper.
The expense-agent dry run used Langfuse and a LangChain callback. Swap the
adapter import for the provider in importer-path.md.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

from kitaru.task import get_task_inputs  # noqa: E402

# AGENT-SPECIFIC: provider adapter. Langfuse matched the expense-agent dry run.
from kitaru_langfuse_importer.adapter import LangfuseAdapter  # noqa: E402

REPLAY_TAG = "kitaru-model-swap"


def each_turn(inputs: object) -> list[object]:
    """Return turn inputs in order. A session with no envelope is one turn."""
    turns = inputs.get("turns") if isinstance(inputs, dict) else None
    if isinstance(turns, list):
        return [turn.get("inputs") if isinstance(turn, dict) else turn for turn in turns]
    return [inputs]


def call_agent(turn_inputs: object, prior: list[tuple[object, object]]) -> object:
    """AGENT-SPECIFIC. One agent call for this turn.

    prior is (turn inputs, reply) for each earlier turn in this conversation.
    Send those messages and replies with this turn. When this turn's inputs
    already contain that history, do not add it a second time.

    The expense-agent dry run built a LangChain agent and tagged the trace:

        agent.invoke(
            {"messages": messages},
            config={
                "callbacks": [CallbackHandler()],
                "metadata": {"langfuse_tags": [REPLAY_TAG]},
            },
        )

    Other providers tag or set an environment the way that provider already
    records traces. Keep the tag kitaru-model-swap so replays can be filtered
    out of production views.
    """
    raise NotImplementedError(turn_inputs, prior)


def run_conversation(inputs: object) -> object:
    """Walk every turn inside the one trace adapter.run opened."""
    prior: list[tuple[object, object]] = []
    result: object = None
    for turn_inputs in each_turn(inputs):
        result = call_agent(turn_inputs, prior)
        prior.append((turn_inputs, result))
    return result


def main() -> None:
    """Read the baseline inputs and record the whole conversation once."""
    inputs = get_task_inputs()
    if inputs is None:
        raise SystemExit("No task inputs. Set KITARU_TASK_ID and KITARU_TASK_INPUTS.")
    LangfuseAdapter().run(run_conversation, inputs)


if __name__ == "__main__":
    main()
