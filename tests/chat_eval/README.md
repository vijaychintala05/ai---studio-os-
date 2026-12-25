# Fictional chat quality evaluation

`python -m pytest -q tests/chat_eval` replays the recorded model replies in
`cases.json`. It goes through the real chat endpoint, including permissions,
privacy masking and ticket creation. The normal SQLite and PostgreSQL CI suites
collect it automatically. There are no network calls to an AI provider.

Each case starts a separate chat. Turns within a case share that chat. The
recordings are hand-authored model replies based on fictional data. A null
recording means StudioOS should handle the turn without calling the provider.
The check scores the kind of result, along with role, draft, and screen
expectations where relevant. Offline scores measure application behavior under
the recorded replies. They do not measure a model's ability to understand Hindi,
Hinglish, or any other language.

Vijay can run `python -m tests.chat_eval.live` separately to score Claude Haiku on the
same cases. Configure the Claude key and, if needed, the Claude model, then set
`STUDIOOS_RATE_MODEL`, `STUDIOOS_INPUT_USD_PER_1M`,
`STUDIOOS_OUTPUT_USD_PER_1M`, and `STUDIOOS_DAILY_USD_CAP` for that model.
Use the operator's configured rate per million tokens and the amount to spend
on this run. The live run sends fictional prompts to the selected provider, uses StudioOS's
normal spending checks in a temporary database, and prints only outcome scores
and failed case IDs. A mismatch returns a nonzero exit code. Keep credentials
and live results out of the repository.

To evaluate OpenAI instead, pass `--provider openai` and configure its key and model.
`python -m tests.chat_eval.live --provider openai --lookup-smoke` runs one fictional records
question and requires a real model lookup and answer. The lookup path is
enabled with conversation mode for OpenAI. Set
`STUDIOOS_CHAT_TOOLS=false` in StudioOS to use the single-call fallback.
`STUDIOOS_MAX_TOOL_ROUNDS` defaults to four total provider calls per turn.
Other providers keep the single-call path. In the lookup path, the model can
request reads or draft directly from the person's message. Once it has read a
record, it can only look up more records or reply with an answer.
