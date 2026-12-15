# Siaga — a family safety agent, traced with Sentry Agent Tracing

**Siaga** ("standby/alert" in Indonesian) answers one question for my family
in Kediri, East Java: *are we safe right now?* It checks recent earthquakes
(BMKG open data) and the next 12 hours of rain (Open-Meteo) with tool calls,
then submits a calm heads-up: `CALM`, `WATCH`, `ACT`, or `UNKNOWN`.

Every run is traced with **Sentry Agent Tracing**: a `gen_ai.invoke_agent`
span wraps `gen_ai.chat` model calls (with token usage) and
`gen_ai.execute_tool` tool calls, grouped into Sentry Conversations.

> Siaga is a family heads-up tool, **not** an official early-warning system.
> For real emergencies, follow BMKG guidance.

## The experiment: v1 vs v2 on identical inputs

The repo ships the agent in two modes and a 12-scenario recorded eval
(fixtures labelled as fixtures, plus one live run):

- **v1** — my first draft: raw tool payloads dumped into context, no cache,
  vague prompt, free-text verdict, temperature 0.9.
- **v2** — what the traces told me to change: compact tool summaries,
  per-run cache, structured `submit_verdict`, and a deterministic guardrail
  that decides the level while the model only explains it. Missing data is
  `UNKNOWN`, never `CALM`.

Scenarios include traps: a far-away tsunami-potential M6.9 (do not panic an
inland family), a near M5.9 from 3 days ago, a very deep M6.1, 98% rain
probability with almost no rain, and two broken-tool cases.

## Run it

```bash
pip install -r requirements.txt

# 1) a model: Ollama (open-weight, no key) ...
ollama pull qwen2.5:3b
#    ... or any OpenAI-compatible endpoint:
export LLM_BASE_URL=https://your-endpoint/v1
export LLM_MODEL=your-model
export LLM_API_KEY=...        # only if your endpoint needs one

# 2) Sentry (free Developer plan includes Agent Tracing)
export SENTRY_DSN=https://...@....ingest.sentry.io/...

# 3) the eval: 12 scenarios x v1/v2, traced
python3 eval.py --live
```

Without `SENTRY_DSN` the same spans are recorded locally and written to
`runs/results.json`, which also powers the demo replay in `docs/`.

## Layout

- `siaga/tools.py` — BMKG + Open-Meteo tools, distance/age compaction, guardrail rules
- `siaga/agent.py` — the tool-calling loop, v1 and v2
- `siaga/tracing.py` — manual Sentry `gen_ai.*` instrumentation
- `siaga/scenarios.py` — the 12 recorded eval scenarios and expected levels
- `eval.py` — runs the comparison, prints the table, writes `runs/results.json`
- `tests/` — guardrail, parsing and distance tests

## Data attribution

Earthquake data: BMKG (Badan Meteorologi, Klimatologi, dan Geofisika) open
data, data.bmkg.go.id. Weather data: Open-Meteo.com, CC BY 4.0.
Built by BosBa0 with AI assistance, as allowed by the challenge rules.
