# AgriLens Evaluation — How to Run Everything

Two automated benchmarks live in this folder, plus the shared plumbing they
use. Both compare the **same 10 LLMs** (5 proprietary, 5 open-weight — see
`config.py`) so results are directly comparable across tasks.

| Benchmark | Script | What it measures |
|---|---|---|
| PDF parser | `eval_parser.py` | How well each LLM turns a govt agromet bulletin PDF into our structured JSON |
| Voicebot | `eval_voicebot.py` | How well the full advisory bot behaves end-to-end (tool choice, hallucination, language, latency, cost) |

Supporting files:

- `config.py` — the 10-model registry with per-token pricing. **Single source
  of truth** for model names; `services/voicebot/model_registry.py` mirrors it.
- `metrics.py` — deterministic scoring functions (recall, precision, Jaccard,
  schema checks). No network calls except the explicitly-named LLM judge.
- `test_queries.json` — 20 voicebot test cases (TC01…TC20), each with the
  query in both languages, the tool it *should* call, the source the answer
  *should* cite, and strings the answer must NOT contain.
- `golden/pdfs/` + `golden/jsons/` — 30 real Vellore bulletins and their
  hand-checked "gold" parses. The parser benchmark scores against these.
- `requirements_eval.txt` — Python dependencies for this folder only.

---

## One-time setup

```bash
cd services/eval
python3 -m venv .venv
.venv/bin/pip install -r requirements_eval.txt
```

API keys go in `services/eval/.env` (already gitignored — never commit it):

| Env var | Needed for | Where to get it |
|---|---|---|
| `GEMINI_API_KEY` | gemini-1.5-flash / 2.5-flash / 1.5-pro | aistudio.google.com (free quota) |
| `ANTHROPIC_API_KEY` | claude-haiku-4-5 | console.anthropic.com (paid) |
| `OPENAI_API_KEY` | gpt-4o-mini | platform.openai.com (paid) |
| `GROQ_API_KEY` | llama-3.1-8b / llama-3.1-70b / gemma-2-9b | console.groq.com (**free**) |
| `OPENROUTER_API_KEY` | mistral-7b / qwen2.5-7b | openrouter.ai/keys (**free**) |

You only need the keys for the models you're running.

---

## Benchmark 1 — PDF parser (`eval_parser.py`)

**What happens:** each of the 30 gold PDFs is sent to each model with the
same parsing prompt the production `pdf_pipeline` uses. The model's JSON is
scored against the hand-checked gold JSON.

```bash
cd services/eval
source .venv/bin/activate

python eval_parser.py                                    # all 10 models × 30 PDFs
python eval_parser.py --models gemini-2.5-flash          # one model
python eval_parser.py --limit 5                          # smoke test: first 5 PDFs
python eval_parser.py --models llama-3.1-8b gemma-2-9b --limit 5
```

**Expect:** a full run is 300 LLM calls per model — with all 10 models,
plan for ~30–60 min (rate limits are the bottleneck; `MAX_CONCURRENCY` in
`config.py` throttles to 3 parallel calls). Rough cost: a few dollars for
the paid models; Groq/OpenRouter models are free.

**Metrics per bulletin:** `json_valid`, `schema_adherence`, `crop_recall`,
`crop_precision`, `field_accuracy`, `action_jaccard`, `livestock_recall`,
`hallucination_rate` (LLM-judge), `cost_usd`, `latency_ms`.

**Output:**

```
services/eval/results/results_parser.csv       ← one row per (model, bulletin)
services/eval/results/results_parser_agg.csv   ← one summary row per model
```

---

## Benchmark 2 — Voicebot end-to-end (`eval_voicebot.py`)

**What happens:** the 20 test cases in `test_queries.json` are POSTed to a
*running* voicebot's `/text` endpoint, and each response is scored: did it
call the right tool, cite the right source, avoid fabrications, reply in the
right language, how long did it take, what did it cost.

**The model under test is selected on the VOICEBOT side** with the
`VOICEBOT_MODEL` env var — the eval script just talks to whatever is running.
So the manual workflow for the 10-model comparison is:

```bash
# Terminal 1 — the voicebot, with the model you want to test:
cd services/voicebot
REQUIRE_AUTH=0 \
VOICEBOT_MODEL=llama-3.1-8b \
GROQ_API_KEY=gsk_... \
.venv/bin/uvicorn main:app --port 8080

# Terminal 2 — the eval:
cd services/eval
source .venv/bin/activate
python eval_voicebot.py                     # all 20 cases
python eval_voicebot.py --ids TC01 TC06     # specific cases
python eval_voicebot.py --url https://...   # a deployed voicebot instead

# Then Ctrl+C the voicebot, change VOICEBOT_MODEL to the next name, repeat.
```

Notes:

- `REQUIRE_AUTH=0` is required locally — otherwise every request gets 401
  (the eval script doesn't send Firebase tokens). Never set it in production.
- Valid `VOICEBOT_MODEL` names = the 10 in `config.py`. A typo falls back to
  `gemini-2.5-flash` with an ERROR log line — watch the voicebot terminal on
  startup.
- Every response carries the model name (`"model"` field + `X-Model` header),
  so a results row can always be traced to the model that produced it.
- The voicebot needs Google credentials for STT-adjacent utilities even when
  testing non-Google models (`gcloud auth application-default login` once).

**Output:**

```
services/eval/results/results_voicebot.csv        ← one row per test case
services/eval/results/results_voicebot_agg.csv    ← aggregate per scenario type
```

Rename or move the CSVs between model runs (e.g.
`results_voicebot_llama-3.1-8b.csv`) — reruns overwrite.

---

## Smoke test — run after EVERY deploy (no phone needed)

`smoke_test.py` exercises the deployed service end-to-end in ~40 seconds:
health, Tamil + English answers, conversation memory, markdown-free spoken
text, TTS in both languages, graceful handling of undecodable audio, and the
advisories bundle — each with a hard latency budget. Exit code 0 = safe.

```bash
cd services/eval
python smoke_test.py                                # against production
python smoke_test.py --url http://localhost:8080    # against local dev
python smoke_test.py --audio tamil_clip.wav         # + real STT accuracy check
```

It signs in as a Firebase *anonymous* user (already enabled). Anonymous
tokens carry no phone number, and the backend routes all phoneless logins to
the **demo** environment — so smoke runs never touch farmer data.

Routine: `gcloud run deploy … && python smoke_test.py` — if it prints
ALL CHECKS PASSED, the deploy is good; no manual phone testing needed for
regressions. (Judgement calls — voice naturalness, advice quality — remain
human work; that's what the evaluator guide is for.)

## Technical stats for the paper (latency, tokens, tool usage)

Beyond the per-run CSVs above, the **voicebot itself** appends one JSON line
per request — automatically, on every environment, forever:

```
gs://agrilens-all/metrics/prod/YYYY-MM-DD.jsonl   ← real farmer traffic
gs://agrilens-all/metrics/demo/YYYY-MM-DD.jsonl   ← team testing + eval runs
```

One readable file per day. Appends are made concurrency-safe with GCS
*generation preconditions* (a write is accepted only if the file hasn't
changed since it was read; a losing writer re-reads and retries) — so
simultaneous requests queue up instead of overwriting each other and **no
line is ever lost**. If GCS is unreachable entirely, records fall back to
`services/voicebot/metrics_demo.jsonl` locally AND a `METRICS_FALLBACK` line
in Cloud Logging, so they're always recoverable.

The prod/demo split is automatic, two ways — and it applies to **all farmer
data** (`farmers/{env}/…`), not just metrics:

1. **Where the server runs** — Cloud Run is detected via its `K_SERVICE` env
   var → `prod`; anywhere else (laptop, eval) → `demo`. Override with
   `APP_ENV` if ever needed.
2. **Who is talking** — phone numbers listed in the `DEMO_PHONE_NUMBERS` env
   var (comma-separated, `+91…` format; the Firebase test number is always
   included) are recognised from the verified login token, and ALL their
   data goes under `demo/` **even on the production server**. Put the team's
   numbers there so demo videos and on-field spot-checks never contaminate
   farmer data.

Each line contains — with **no query/response text and no raw farmer id**
(only lengths and a 12-char one-way hash, so the log is publishable):

| Field | Meaning |
|---|---|
| `ts`, `env`, `kind` | timestamp, prod/demo, voice/text/tts |
| `model`, `provider` | which LLM served the turn (the VOICEBOT_MODEL toggle) |
| `stt_ms`, `llm_ms`, `total_ms` | stage latencies (voice turns have all three) |
| `tool_rounds`, `tools_called` | agentic-loop behaviour per turn |
| `input_tokens`, `output_tokens` | for cost calculations (pricing in `config.py`) |
| `stt_failed` | present when speech recognition failed (STT failure rate) |
| `engine`, `tts_ms`, `audio_bytes` | TTS records: edge vs google-fallback, speed |
| `farmer`, `session_id`, `language`, `query_chars`, `response_chars` | usage patterns |

Pull and analyse (examples):

```bash
# All field data as one file
gcloud storage cat 'gs://agrilens-all/metrics/prod/*.jsonl' > prod_metrics.jsonl

# Median LLM latency per model, from demo runs
gcloud storage cat 'gs://agrilens-all/metrics/demo/*.jsonl' \
  | python3 -c "
import json, sys, statistics as st
from collections import defaultdict
d = defaultdict(list)
for line in sys.stdin:
    r = json.loads(line)
    if r.get('llm_ms') is not None: d[r.get('model')].append(r['llm_ms'])
for m, v in sorted(d.items()):
    print(f'{m:20} n={len(v):4}  median={st.median(v):6.0f}ms  p95={sorted(v)[int(len(v)*.95)-1]:6.0f}ms')"
```

The `/text` and `/voice` responses also carry `timings_ms` and `usage`
inline, so `eval_voicebot.py` can log per-case latency/tokens/cost straight
from the response instead of only wall-clock time.

## App & UI metrics (our own, not Google Analytics)

UI events flow to **two sinks from one call site** (`app_events.dart`):

1. **Our research pipeline** — rigid, PII-free events (name + numbers only,
   batched every 30s) to `/app_events` → the same `metrics/{env}/` log.
   Source of truth for the paper: joinable with server records, demo/prod
   separated, raw and exportable (`kind == "app"`).
2. **Firebase Analytics** (consent form v3 covers it) — the same events with
   an `al_` prefix (e.g. `al_voice_turn`), plus screen views and an
   `app_language` user property. Use the Firebase console for visual DAU /
   retention / funnel dashboards; use **DebugView** for live per-device
   event streams during moderated evaluation sessions.

| Event | Fields | What it answers |
|---|---|---|
| `app_open` | tag=ta\|en | DAU/WAU, language preference split |
| `voice_turn` | ms, tag=ok\|stt_error\|error | client-perceived latency (vs server `total_ms` = network overhead); voice success rate |
| `text_turn` | ms, tag | typing vs voice usage ratio |
| `recording` | ms | how long farmers speak per turn |
| `tts_replay` | — | replays = the spoken answer was missed/unclear (audio-UX signal) |
| `stt_retry_tap` | — | recovery-flow usage after STT failures |
| `lang_toggle` | tag=new lang | language switching behaviour |
| `tab_view` | tag=vaani\|advisories\|profile | which screens actually get used |
| `advisories_refresh` | — | pull-to-refresh engagement |
| `profile_autosave` | tag=synced\|offline_queued | how often farmers edit; offline frequency in the field |
| `onboarding_done` | ms, n=crops | setup friction (time to complete) |

Suggested paper metrics derivable from these + server records: task success
rate (voice_turn ok / all), median end-to-end latency by network (client ms −
server ms), STT failure & recovery rates, feature adoption (tab_view mix),
offline incidence (autosave queued share), retention (distinct `farmer`
hashes per day across days).

Known limitation: events buffered while fully offline are lost if the app is
killed before signal returns — server-side voice metrics (the critical ones)
are unaffected.

## Human evaluation

Automated metrics can't judge Tamil naturalness or spoken usability — that's
the human panel's job. The protocol, rating scales, and evaluator scripts are
in `AgriLens_Human_Evaluator_Guide_v2.docx` (repo root).

## Common problems

| Symptom | Cause / fix |
|---|---|
| Every voicebot case fails with 401 | Voicebot started without `REQUIRE_AUTH=0` |
| `429` / rate-limit errors mid-run | Lower `MAX_CONCURRENCY` in `config.py`, or rerun with `--models` one at a time |
| OpenRouter free models time out | Free tier is heavily queued at peak times — retry later |
| Wrong model in results | Check the `model` field in responses; the voicebot logs the active model at startup |
