# Report rules

Hand-written fallback for section 9. Use this only when `scripts/build_report.py` fails. Say that it failed and why, then write `kitaru-model-swap-report.md` in this shape.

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
