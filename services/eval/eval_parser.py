"""
AgriLens Evaluation — PDF Parser Multi-LLM Benchmark

Runs each of the 30 gold PDFs through every configured LLM and records:
  • json_valid          — did the model return parseable JSON?
  • schema_adherence    — fraction of required top-level keys present
  • crop_recall         — fraction of gold crops found in output
  • crop_precision      — fraction of predicted crops that are in gold
  • field_accuracy      — fraction of required per-advisory fields filled
  • action_jaccard      — token overlap between predicted and gold action fields
  • livestock_recall    — fraction of gold livestock advisories matched
  • hallucination_rate  — LLM-judge estimate (Gemini mini, runs once per bulletin)
  • cost_usd            — estimated API cost for this bulletin
  • latency_ms          — wall-clock time for the LLM call

Usage
-----
    # From services/eval/
    pip install -r requirements_eval.txt
    export GEMINI_API_KEY=...        # or set GCP_PROJECT for Vertex
    export ANTHROPIC_API_KEY=...     # for Claude Haiku
    export OPENAI_API_KEY=...        # for GPT-4o-mini

    python eval_parser.py                          # all models, all bulletins
    python eval_parser.py --models gemini-2.5-flash gemini-1.5-flash
    python eval_parser.py --limit 5               # quick smoke test (first 5 PDFs)

Output
------
    results/results_parser.csv        (per-bulletin rows)
    results/results_parser_agg.csv    (per-model summary statistics)
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

# Load .env before anything else (handles spaces around = correctly)
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

import fitz  # PyMuPDF — pip install pymupdf

# ── Path setup ────────────────────────────────────────────────────────────────
THIS_DIR   = Path(__file__).parent
GOLDEN_DIR = THIS_DIR / "golden"
RESULTS_DIR = THIS_DIR / "results"
RESULTS_DIR.mkdir(exist_ok=True)

sys.path.insert(0, str(THIS_DIR / "../pdf_pipeline"))   # for SYSTEM_PROMPT / PARSE_PROMPT

# ── Local imports ─────────────────────────────────────────────────────────────
from config import (
    MODELS, MODEL_BY_NAME, LLMConfig,
    REQUIRED_BULLETIN_KEYS, REQUIRED_CROP_ADVISORY_KEYS,
    REQUIRED_LIVESTOCK_ADVISORY_KEYS, GOLDEN_PDFS_DIR, GOLDEN_JSONS_DIR,
)
from metrics import (
    json_valid, schema_adherence, crop_recall, crop_precision,
    field_accuracy, action_jaccard, action_similarity_discrete,
    livestock_recall, hallucination_rate_llm,
    tamil_quality_bulk,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("eval_parser")

# ── Pull prompt strings from the production parser ────────────────────────────
try:
    from parser import SYSTEM_PROMPT, PARSE_PROMPT  # type: ignore
except ImportError:
    log.warning("Could not import SYSTEM_PROMPT from parser.py — using fallback")
    SYSTEM_PROMPT = (
        "You are an agricultural bulletin parser. Extract structured data "
        "from Indian agromet advisory bulletins as valid JSON."
    )
    PARSE_PROMPT = (
        "Extract all crop and livestock advisories from this bulletin text "
        "and return a JSON object matching the BulletinOutput schema.\n\n"
        "BULLETIN TEXT:\n{text}"
    )


# ── PDF → text ────────────────────────────────────────────────────────────────

def extract_text_local(pdf_path: Path) -> str:
    doc   = fitz.open(str(pdf_path))
    pages = [page.get_text("text").strip() for page in doc]
    doc.close()
    return "\n\n".join(p for p in pages if p)


# ── LLM call dispatchers ──────────────────────────────────────────────────────

_GOOGLE_CALL_TIMEOUT_MS = 120_000  # 2 min — a hung request (observed once, no
# apparent cause in the PDF itself) would otherwise block a background run
# indefinitely; the existing 429 retry loop only ever sleeps up to 60s total,
# so anything longer than this is a stuck call, not a slow-but-alive one.


def _call_google(cfg: LLMConfig, prompt: str) -> tuple[dict, int, int]:
    """Returns (parsed_dict, input_tokens, output_tokens)."""
    import os
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GEMINI_API_KEY")
    client  = (
        genai.Client(api_key=api_key)
        if api_key
        else genai.Client(
            vertexai=True,
            project=os.environ["GCP_PROJECT"],
            location="us-central1",
        )
    )

    gen_kwargs = dict(cfg.gen_kwargs)
    thinking_budget = gen_kwargs.pop("thinking_budget", None)

    config_kwargs: dict[str, Any] = {
        "system_instruction": SYSTEM_PROMPT,
        "response_mime_type": "application/json",
        "http_options": types.HttpOptions(timeout=_GOOGLE_CALL_TIMEOUT_MS),
        **{k: v for k, v in gen_kwargs.items()},
    }
    if thinking_budget is not None:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)

    response = client.models.generate_content(
        model=cfg.model_id,
        contents=prompt,
        config=types.GenerateContentConfig(**config_kwargs),
    )

    raw      = response.text or ""
    usage    = response.usage_metadata
    in_tok   = getattr(usage, "prompt_token_count",     0) or 0
    out_tok  = getattr(usage, "candidates_token_count", 0) or 0

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = {}

    return parsed, in_tok, out_tok


def _call_anthropic(cfg: LLMConfig, prompt: str) -> tuple[dict, int, int]:
    import anthropic  # pip install anthropic

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    gen_kwargs = dict(cfg.gen_kwargs)

    message = client.messages.create(
        model=cfg.model_id,
        system=SYSTEM_PROMPT + "\nReturn ONLY valid JSON.",
        messages=[{"role": "user", "content": prompt}],
        **gen_kwargs,
    )
    raw     = message.content[0].text if message.content else ""
    in_tok  = message.usage.input_tokens
    out_tok = message.usage.output_tokens

    # Claude sometimes wraps JSON in markdown fences
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = {}

    return parsed, in_tok, out_tok


def _call_openai(cfg: LLMConfig, prompt: str) -> tuple[dict, int, int]:
    from openai import OpenAI  # pip install openai

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    gen_kwargs = dict(cfg.gen_kwargs)

    resp = client.chat.completions.create(
        model=cfg.model_id,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT + "\nReturn ONLY valid JSON."},
            {"role": "user",   "content": prompt},
        ],
        response_format={"type": "json_object"},
        **gen_kwargs,
    )
    raw     = resp.choices[0].message.content or ""
    in_tok  = resp.usage.prompt_tokens
    out_tok = resp.usage.completion_tokens

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = {}

    return parsed, in_tok, out_tok


def _call_groq(cfg: LLMConfig, prompt: str) -> tuple[dict, int, int]:
    """
    Groq uses an OpenAI-compatible API — same SDK, different base URL.
    Free tier: ~14,400 req/day for 8B models, 30 req/min for 70B.
    """
    from openai import OpenAI

    client   = OpenAI(api_key=os.environ["GROQ_API_KEY"], base_url="https://api.groq.com/openai/v1")
    gen_kwargs = {k: v for k, v in cfg.gen_kwargs.items() if k in ("temperature", "max_tokens")}

    resp = client.chat.completions.create(
        model=cfg.model_id,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT + "\nReturn ONLY valid JSON."},
            {"role": "user",   "content": prompt},
        ],
        **gen_kwargs,
    )
    raw     = resp.choices[0].message.content or ""
    in_tok  = resp.usage.prompt_tokens
    out_tok = resp.usage.completion_tokens

    # Groq models don't natively support response_format=json_object on all models;
    # strip any markdown fences the model may add.
    raw = raw.strip()
    if raw.startswith("```"):
        parts = raw.split("```")
        raw = parts[1].lstrip("json").strip() if len(parts) > 1 else raw

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = {}

    return parsed, in_tok, out_tok


def _call_openrouter(cfg: LLMConfig, prompt: str) -> tuple[dict, int, int]:
    """
    OpenRouter exposes an OpenAI-compatible API with free-tier models (":free" suffix).
    No deposit required — sign up at openrouter.ai, copy the key, done.
    Rate limits apply on free models but are fine for eval runs.
    """
    from openai import OpenAI

    client = OpenAI(
        api_key=os.environ["OPENROUTER_API_KEY"],
        base_url="https://openrouter.ai/api/v1",
    )
    gen_kwargs = {k: v for k, v in cfg.gen_kwargs.items() if k in ("temperature", "max_tokens")}

    resp = client.chat.completions.create(
        model=cfg.model_id,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT + "\nReturn ONLY valid JSON."},
            {"role": "user",   "content": prompt},
        ],
        **gen_kwargs,
    )
    raw     = resp.choices[0].message.content or ""
    in_tok  = resp.usage.prompt_tokens  if resp.usage else 0
    out_tok = resp.usage.completion_tokens if resp.usage else 0

    raw = raw.strip()
    if raw.startswith("```"):
        parts = raw.split("```")
        raw = parts[1].lstrip("json").strip() if len(parts) > 1 else raw

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = {}

    return parsed, in_tok, out_tok


_DISPATCH = {
    "google":      _call_google,
    "anthropic":   _call_anthropic,
    "openai":      _call_openai,
    "groq":        _call_groq,
    "openrouter":  _call_openrouter,
}


# ── Per-bulletin evaluation ───────────────────────────────────────────────────

# Every model's parsed output is saved here, independent of the metrics CSV.
# If a bug in the SCORING logic surfaces later (as the aggregation bug did),
# the already-paid-for LLM outputs can be re-scored from disk with zero
# additional API cost instead of re-running the whole eval.
PARSED_OUTPUTS_DIR = RESULTS_DIR / "parsed_outputs"


def _save_parsed_output(model_name: str, bulletin_stem: str, parsed: dict,
                        error: str | None) -> None:
    out_dir = PARSED_OUTPUTS_DIR / model_name
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"parsed": parsed, "error": error or None}
    (out_dir / f"{bulletin_stem}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def eval_one(
    pdf_path:   Path,
    gold:       dict,
    cfg:        LLMConfig,
    gemini_judge_client=None,
) -> dict[str, Any]:
    """Run one PDF through one model and return a flat metrics dict."""
    bulletin_text = extract_text_local(pdf_path)
    prompt = PARSE_PROMPT.format(text=bulletin_text[:14000])

    call_fn = _DISPATCH[cfg.provider]
    # gemma-4-31b's errors say "upstream_provider_shared_pool" — a pool
    # shared across ALL OpenRouter users, more persistent than Groq's
    # per-account limit — so it gets the most patient schedule.
    if cfg.provider == "openrouter":
        max_retries, backoff_base = 8, 45
    elif cfg.provider == "groq":
        max_retries, backoff_base = 6, 30
    else:
        max_retries, backoff_base = 3, 20
    call_elapsed_s = 0.0  # actual API call time only — excludes retry sleep()
    for attempt in range(max_retries):
        t_call = time.perf_counter()
        try:
            parsed, in_tok, out_tok = call_fn(cfg, prompt)
            call_elapsed_s += time.perf_counter() - t_call
            error = None
            break
        except Exception as exc:  # noqa: BLE001
            call_elapsed_s += time.perf_counter() - t_call
            exc_str = str(exc)
            if "429" in exc_str and attempt < max_retries - 1:
                wait = backoff_base * (attempt + 1)
                log.warning("  %s rate-limited on %s — retry in %ds", cfg.name, pdf_path.name, wait)
                time.sleep(wait)  # deliberately NOT counted in latency_ms
            else:
                log.error("  %s failed on %s: %s", cfg.name, pdf_path.name, exc)
                parsed, in_tok, out_tok = {}, 0, 0
                error = exc_str
                break
    latency_ms = call_elapsed_s * 1000

    cost = cfg.cost_usd(in_tok, out_tok)

    # Persist the parsed output immediately — this is the expensive artifact;
    # everything below (judge calls, metric scoring) can be redone later for
    # free by reloading this file, so a scoring bug never means re-paying.
    _save_parsed_output(cfg.name, pdf_path.stem, parsed, error)

    # Validate JSON: re-serialise parsed to get the raw string back if needed
    raw_text = json.dumps(parsed) if parsed else ""
    is_valid = bool(parsed) and json_valid(raw_text)

    hall = hallucination_rate_llm(
        bulletin_text, parsed, gemini_judge_client
    ) if gemini_judge_client else {
        "hallucination_rate": float("nan"),
        "hallucinated_count": None,
        "total_advisories": None,
        "examples": [],
    }

    # Tamil translation quality — LLM-as-judge using research log 1-5 rubric
    tamil_quality = (
        tamil_quality_bulk(parsed, gemini_judge_client)
        if gemini_judge_client
        else float("nan")
    )

    return {
        "bulletin":              pdf_path.stem,
        "model":                 cfg.name,
        "json_valid":            int(is_valid),
        "schema_adherence":      round(schema_adherence(parsed, REQUIRED_BULLETIN_KEYS), 4),
        "crop_recall":           round(crop_recall(parsed, gold), 4),
        "crop_precision":        round(crop_precision(parsed, gold), 4),
        "field_accuracy":        round(field_accuracy(parsed, gold, REQUIRED_CROP_ADVISORY_KEYS), 4),
        # action_jaccard: continuous Jaccard overlap (0–1)
        "action_jaccard":        round(action_jaccard(parsed, gold), 4),
        # action_similarity: discrete 0/1/2 scale from research log spec
        "action_similarity_02":  round(action_similarity_discrete(parsed, gold), 4),
        "livestock_recall":      round(livestock_recall(parsed, gold), 4),
        # Tamil translation quality: 1–5 rubric (research log Section 2B)
        "tamil_quality_score":   round(tamil_quality, 4) if tamil_quality == tamil_quality else float("nan"),
        "hallucination_rate":    hall["hallucination_rate"],
        "hallucinated_count":    hall["hallucinated_count"],
        "total_advisories_judged": hall["total_advisories"],
        "input_tokens":          in_tok,
        "output_tokens":         out_tok,
        "cost_usd":              round(cost, 6),
        "latency_ms":            round(latency_ms, 1),
        "error":                 error or "",
    }


# ── Main ──────────────────────────────────────────────────────────────────────

CSV_FIELDNAMES = [
    "bulletin", "model", "json_valid", "schema_adherence",
    "crop_recall", "crop_precision", "field_accuracy",
    "action_jaccard", "action_similarity_02",   # continuous + discrete action scores
    "livestock_recall",
    "tamil_quality_score",                       # 1-5 rubric (research log §2B)
    "hallucination_rate", "hallucinated_count",
    "total_advisories_judged", "input_tokens", "output_tokens",
    "cost_usd", "latency_ms", "error",
]

# Aggregated (mean_*) in the summary CSV — must stay numeric even after a
# round-trip through csv.DictReader, which returns every field as a string.
NUMERIC_KEYS = [
    "json_valid", "schema_adherence", "crop_recall", "crop_precision",
    "field_accuracy", "action_jaccard", "action_similarity_02",
    "livestock_recall", "tamil_quality_score",
    "hallucination_rate",  # was missing — computed per-row but never summarized
    "cost_usd", "latency_ms",
]


def _coerce_numeric(row: dict) -> dict:
    """Casts NUMERIC_KEYS fields back to float after a CSV round-trip.

    Without this, a row loaded from disk (e.g. a model skipped this run
    because it was already complete) fails `isinstance(v, (int, float))` in
    the aggregation step below — silently excluding it from mean_* even
    though its raw data is intact. That looked like the CSV "losing" a
    model's results whenever a later run only asked for OTHER models.
    """
    for k in NUMERIC_KEYS:
        v = row.get(k, "")
        if v == "":
            continue
        try:
            row[k] = float(v)
        except (TypeError, ValueError):
            pass  # leave non-numeric junk as-is; the isinstance check below still guards it
    return row


def run(models: list[LLMConfig], limit: int | None = None, use_judge: bool = True) -> None:
    pdfs_dir  = THIS_DIR / GOLDEN_PDFS_DIR
    jsons_dir = THIS_DIR / GOLDEN_JSONS_DIR

    pdf_files = sorted(pdfs_dir.glob("*.pdf"))[:limit]
    if not pdf_files:
        log.error("No PDFs found in %s", pdfs_dir)
        sys.exit(1)

    log.info("Evaluating %d bulletins × %d models", len(pdf_files), len(models))

    # Optionally use Gemini judge for hallucination detection
    judge_client = None
    if use_judge:
        try:
            from google import genai as _genai
            api_key = os.environ.get("GEMINI_API_KEY")
            judge_client = (
                _genai.Client(api_key=api_key)
                if api_key
                else _genai.Client(
                    vertexai=True,
                    project=os.environ.get("GCP_PROJECT", ""),
                    location="us-central1",
                )
            )
            log.info("LLM hallucination judge: enabled (gemini-2.5-flash)")
        except Exception as exc:
            log.warning("Judge disabled: %s", exc)

    out_path = RESULTS_DIR / "results_parser.csv"

    # ── Load existing results to skip already-completed (bulletin, model) pairs ─
    # This prevents re-running successful rows when adding new models or retrying.
    existing_ok: set[tuple[str, str]] = set()
    existing_rows: list[dict] = []
    if out_path.exists():
        with out_path.open(encoding="utf-8") as ef:
            for row in csv.DictReader(ef):
                row = _coerce_numeric(row)
                existing_rows.append(row)
                if not row.get("error"):
                    existing_ok.add((row["bulletin"], row["model"]))
        log.info("Loaded %d existing rows (%d successful, will skip those)",
                 len(existing_rows), len(existing_ok))

    rows: list[dict] = list(existing_rows)

    # Append new results; write header only if file is new
    file_mode = "a" if out_path.exists() else "w"
    with out_path.open(file_mode, newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
        if file_mode == "w":
            writer.writeheader()

        for pdf_path in pdf_files:
            json_path = jsons_dir / (pdf_path.stem + ".json")
            if not json_path.exists():
                log.warning("No gold JSON for %s — skipping", pdf_path.name)
                continue

            with json_path.open(encoding="utf-8") as jf:
                gold = json.load(jf)

            for cfg in models:
                if (pdf_path.stem, cfg.name) in existing_ok:
                    log.info("  %-30s  →  %s [SKIP — already done]", pdf_path.name, cfg.name)
                    continue
                log.info("  %-30s  →  %s", pdf_path.name, cfg.name)
                row = eval_one(pdf_path, gold, cfg, judge_client)
                writer.writerow(row)
                rows.append(row)
                f.flush()  # write incrementally — survive crashes
                # Pacing gap between calls to free-tier providers. OpenRouter's
                # gemma-4-31b errors say "upstream_provider_shared_pool" — a
                # pool shared across ALL OpenRouter users, not just our own
                # request rate, so it gets the longer gap; Groq's errors were
                # our own per-account rate limit, which slower pacing directly
                # helps more reliably.
                if cfg.provider == "groq":
                    time.sleep(5)
                elif cfg.provider == "openrouter":
                    time.sleep(10)

    log.info("Results saved: %s", out_path)

    # ── Aggregate summary ──────────────────────────────────────────────────
    import statistics as stats

    # A retried (bulletin, model) pair appends a NEW row rather than replacing
    # the old (failed) one — results_parser.csv is append-only by design, so
    # retries accumulate. Keep only the latest attempt per pair for scoring,
    # or a retry that fixes a 429 would still get averaged in with its own
    # stale failure (inflating n_bulletins/n_errors past the true 30).
    latest_by_pair: dict[tuple[str, str], dict] = {}
    for r in rows:
        latest_by_pair[(r["bulletin"], r["model"])] = r
    rows = list(latest_by_pair.values())

    agg_path = RESULTS_DIR / "results_parser_agg.csv"
    agg_fields = ["model"] + [f"mean_{k}" for k in NUMERIC_KEYS] + ["n_bulletins", "n_errors"]

    # Load any existing agg rows (e.g. manually added baselines) so we don't overwrite them
    existing_agg: dict[str, dict] = {}
    if agg_path.exists():
        with agg_path.open(encoding="utf-8") as eaf:
            for agg_row in csv.DictReader(eaf):
                existing_agg[agg_row["model"]] = agg_row

    from itertools import groupby
    sorted_rows = sorted(rows, key=lambda r: r["model"])

    # Models computed in this run
    computed_models: set[str] = set()

    with agg_path.open("w", newline="", encoding="utf-8") as af:
        agg_writer = csv.DictWriter(af, fieldnames=agg_fields)
        agg_writer.writeheader()
        for model_name, group in groupby(sorted_rows, key=lambda r: r["model"]):
            grp = list(group)
            agg_row: dict[str, Any] = {"model": model_name}
            for k in NUMERIC_KEYS:
                vals = [r[k] for r in grp if isinstance(r[k], (int, float)) and r[k] == r[k]]
                agg_row[f"mean_{k}"] = round(stats.mean(vals), 4) if vals else ""
            agg_row["n_bulletins"] = len(grp)
            agg_row["n_errors"]    = sum(1 for r in grp if r["error"])
            agg_writer.writerow(agg_row)
            computed_models.add(model_name)

        # Preserve existing agg rows for models NOT recomputed this run
        for model_name, agg_row in existing_agg.items():
            if model_name not in computed_models:
                agg_writer.writerow(agg_row)
                log.info("Preserved existing agg row for %s (not rerun this session)", model_name)

    log.info("Aggregate summary saved: %s", agg_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="AgriLens PDF parser benchmark")
    parser.add_argument(
        "--models", nargs="+",
        choices=list(MODEL_BY_NAME.keys()),
        default=None,
        help="Subset of models to run (default: all)",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Max number of bulletins to evaluate (useful for smoke tests)",
    )
    parser.add_argument(
        "--no-judge", action="store_true",
        help="Skip the LLM-as-judge hallucination check (faster, no extra API cost)",
    )
    args = parser.parse_args()

    selected = (
        [MODEL_BY_NAME[n] for n in args.models]
        if args.models
        else MODELS
    )
    run(selected, limit=args.limit, use_judge=not args.no_judge)


if __name__ == "__main__":
    main()
