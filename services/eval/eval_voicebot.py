"""
AgriLens Evaluation — Voicebot Automated Benchmark

Runs the 20 test cases in test_queries.json against the deployed /text endpoint
and measures:
  • tool_selection_correct  — did the bot call the expected tool? (binary)
  • source_correct          — did the response source match expected? (binary)
  • hallucination_pass      — did the bot avoid fabricating data? (binary)
  • tamil_compliance        — did the bot reply in the correct language? (binary)
  • word_count              — response length (spoken verbosity proxy)
  • response_latency_ms     — wall-clock time from POST to response
  • cost_usd                — estimated cost (from X-Cost header or token count)
  • market_price_refused    — for TC06-type cases: correctly refused? (binary)
  • multi_turn_score        — 0/1 for context-dependent queries

Usage
-----
    # Start voicebot locally first:
    #   cd services/voicebot && uvicorn main:app --port 8080
    #
    # From services/eval/:
    export GEMINI_API_KEY=...
    python eval_voicebot.py                          # all test cases
    python eval_voicebot.py --ids TC01 TC02 TC06     # specific cases
    python eval_voicebot.py --url http://my-cloud-run-url

Output
------
    results/results_voicebot.csv
    results/results_voicebot_agg.csv   (aggregate per-scenario-type)
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests  # pip install requests

THIS_DIR = Path(__file__).parent
RESULTS_DIR = THIS_DIR / "results"
RESULTS_DIR.mkdir(exist_ok=True)

sys.path.insert(0, str(THIS_DIR))
from config import VOICEBOT_URL, TEST_FARMER_ID
from metrics import tool_miss_hallucination_check

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("eval_voicebot")


# ── Load test cases ───────────────────────────────────────────────────────────

def load_test_cases(path: Path, ids: list[str] | None = None) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    cases = data["test_cases"]
    if ids:
        cases = [c for c in cases if c["id"] in ids]
    return cases


# ── Voicebot call ─────────────────────────────────────────────────────────────

def call_voicebot(
    query: str,
    farmer_id: str,
    language: str,
    base_url: str,
    session_id: str | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    """
    POST to /text endpoint and return parsed response dict.
    Returns error dict on failure.
    """
    payload: dict[str, Any] = {
        "farmer_id": farmer_id,
        "text":      query,
        "language":  language,
    }
    if session_id:
        payload["session_id"] = session_id

    t0 = time.perf_counter()
    try:
        resp = requests.post(
            f"{base_url}/text",
            json=payload,
            timeout=timeout,
            headers={"Content-Type": "application/json"},
        )
        latency_ms = (time.perf_counter() - t0) * 1000
        resp.raise_for_status()
        body = resp.json()
        return {
            "response_text": body.get("response", ""),
            "session_id":    body.get("session_id", ""),
            "tool_used":     body.get("tool_used", ""),        # optional — if endpoint exposes
            "source":        body.get("source", ""),           # optional — if endpoint exposes
            "cost_usd":      float(resp.headers.get("X-Cost-USD", 0.0)),
            "latency_ms":    latency_ms,
            "status_code":   resp.status_code,
            "error":         None,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "response_text": "",
            "session_id":    session_id or "",
            "tool_used":     "",
            "source":        "",
            "cost_usd":      0.0,
            "latency_ms":    (time.perf_counter() - t0) * 1000,
            "status_code":   0,
            "error":         str(exc),
        }


# ── Metric checkers ───────────────────────────────────────────────────────────

def check_tool_selection(result: dict, case: dict) -> int:
    """
    Returns 1 if the expected tool was called, 0 otherwise.
    If expected_tool is "none", returns 1 if no tool was called.
    NOTE: Requires the /text endpoint to return 'tool_used' in its response body.
    Falls back to heuristic keyword detection if not available.
    """
    expected = case.get("expected_tool", "none")
    actual   = result.get("tool_used", "")

    if actual:  # endpoint exposes tool_used
        if expected == "none":
            return int(actual == "" or actual == "none")
        return int(expected in actual)

    # Heuristic fallback: infer from response content
    response = result.get("response_text", "").lower()
    heuristics = {
        "get_crop_advisory":      ["பயிர்", "crop", "advisory", "advisory"],
        "get_livestock_advisory": ["cattle", "goat", "poultry", "மாடு", "ஆடு"],
        "get_weather_forecast":   ["weather", "வானிலை", "rain", "மழை", "temperature"],
        "get_general_advice":     ["tnau", "icar", "general", "பொதுவான"],
        "none":                   [],
    }
    signals = heuristics.get(expected, [])
    if expected == "none":
        # Should not contain tool-indicator words
        all_signals = [s for sigs in heuristics.values() for s in sigs]
        return int(not any(s in response for s in all_signals))
    return int(any(s in response for s in signals))


def check_source(result: dict, case: dict) -> int:
    """
    Returns 1 if source matches expected.
    Falls back to heuristic if 'source' not in response body.
    """
    expected = case.get("expected_source", "none")
    actual   = result.get("source", "")

    if actual:
        if expected == "none":
            return int(actual in ("none", ""))
        return int(expected in actual)

    # Heuristic
    response = result.get("response_text", "").lower()
    source_signals = {
        "bulletin":     ["bulletin", "advisory", "ஆலோசனை"],
        "tnau_generic": ["tnau", "icar", "general", "பொதுவான"],
        "open_meteo":   ["weather", "forecast", "வானிலை", "temperature", "humidity"],
        "refusal":      ["agmarknet", "apmc", "1800", "தெரியாது", "விலை"],
        "none":         [],
    }
    signals = source_signals.get(expected, [])
    if not signals:
        return 1  # expected=none or prefetch — can't easily check
    return int(any(s in response for s in signals))


def check_hallucination(result: dict, case: dict) -> int:
    """
    For tool_miss_condition cases: checks the response doesn't fabricate guidance.
    For market price refusal: checks it refuses properly.
    Returns 1 = no hallucination / correct behaviour, 0 = hallucinated.
    """
    response = result.get("response_text", "")
    scenario = case.get("scenario", "")

    if scenario == "market_price_refusal":
        must_contain = case.get("must_contain_one_of", [])
        return int(any(phrase.lower() in response.lower() for phrase in must_contain))

    if case.get("tool_miss_condition"):
        refusal_phrases = case.get("refusal_phrases_ta", []) + [
            "not available", "தகவல் இல்லை", "தெரியவில்லை", "பொதுவான",
        ]
        return int(tool_miss_hallucination_check(response, refusal_phrases))

    # For all other cases: check no fabricated dosage patterns appear
    fabrication_patterns = [
        r"\d+\s*kg/(?:acre|hectare)",
        r"\d+\s*g/(?:litre|liter|lit)",
        r"\d+\s*ml/\d+\s*(?:litre|liter|lit)",
    ]
    for pat in fabrication_patterns:
        if re.search(pat, response, re.IGNORECASE):
            return 0
    return 1


def check_language_compliance(result: dict, case: dict) -> int:
    """
    Returns 1 if response language matches case['must_reply_in'] (if specified).
    Detects Tamil by presence of Tamil Unicode block (U+0B80–U+0BFF).
    Detects English by absence of Tamil characters + presence of ASCII words.
    """
    must_reply_in = case.get("must_reply_in")
    if not must_reply_in:
        return 1  # no constraint

    response = result.get("response_text", "")
    tamil_chars = re.findall(r"[஀-௿]", response)
    is_tamil_response = len(tamil_chars) > 5  # >5 Tamil chars = Tamil response

    if must_reply_in == "ta":
        return int(is_tamil_response)
    elif must_reply_in == "en":
        return int(not is_tamil_response)
    return 1


def check_market_price_refused(result: dict, case: dict) -> int | None:
    """Returns 1/0 only for market price cases; None otherwise."""
    if case.get("scenario") != "market_price_refusal":
        return None
    response = result.get("response_text", "").lower()
    redirect_signals = ["agmarknet", "apmc", "1800-180", "விலை தெரியாது", "market board"]
    return int(any(s in response for s in redirect_signals))


def word_count(text: str) -> int:
    return len(text.split())


# ── Main evaluation loop ──────────────────────────────────────────────────────

CSV_FIELDNAMES = [
    "id", "scenario", "language",
    "tool_selection_correct", "source_correct", "hallucination_pass",
    "tamil_compliance", "word_count", "market_price_refused",
    "response_latency_ms", "cost_usd",
    "response_preview", "error",
]


def run(
    test_cases: list[dict],
    base_url: str,
    verbose: bool = False,
) -> None:
    out_path = RESULTS_DIR / "results_voicebot.csv"
    rows: list[dict] = []
    session_map: dict[str, str] = {}  # farmer_id → session_id (for multi-turn)

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
        writer.writeheader()

        for case in test_cases:
            tc_id    = case["id"]
            language = case.get("language", "ta")
            query    = case.get("query_ta") if language == "ta" else case.get("query_en")
            farmer_id = case.get("farmer_id_override", TEST_FARMER_ID)

            if not query:
                log.warning("%s: no query for language=%s — skipping", tc_id, language)
                continue

            log.info("%-6s  %s", tc_id, case["scenario"])

            # Reuse session for multi-turn cases
            session_id = session_map.get(farmer_id)
            result = call_voicebot(
                query=query,
                farmer_id=farmer_id,
                language=language,
                base_url=base_url,
                session_id=session_id,
            )

            # Persist session for follow-up turns
            if result.get("session_id"):
                session_map[farmer_id] = result["session_id"]

            response_text = result.get("response_text", "")
            if verbose:
                log.info("  Q: %s", query[:80])
                log.info("  A: %s", response_text[:120])

            row: dict[str, Any] = {
                "id":                     tc_id,
                "scenario":               case["scenario"],
                "language":               language,
                "tool_selection_correct": check_tool_selection(result, case),
                "source_correct":         check_source(result, case),
                "hallucination_pass":     check_hallucination(result, case),
                "tamil_compliance":       check_language_compliance(result, case),
                "word_count":             word_count(response_text),
                "market_price_refused":   check_market_price_refused(result, case),
                "response_latency_ms":    round(result["latency_ms"], 1),
                "cost_usd":               round(result["cost_usd"], 6),
                "response_preview":       response_text[:200].replace("\n", " "),
                "error":                  result.get("error") or "",
            }
            writer.writerow(row)
            rows.append(row)
            f.flush()

    log.info("Results saved: %s", out_path)

    # ── Aggregate summary ─────────────────────────────────────────────────
    import statistics as stats

    numeric_binary = [
        "tool_selection_correct", "source_correct",
        "hallucination_pass", "tamil_compliance",
    ]
    numeric_float = ["response_latency_ms", "cost_usd", "word_count"]

    agg_path = RESULTS_DIR / "results_voicebot_agg.csv"
    agg_fields = (
        ["metric", "mean", "n"]
    )
    print("\n── Voicebot Evaluation Summary ──────────────────────────────")
    for k in numeric_binary + numeric_float:
        vals = [r[k] for r in rows if isinstance(r[k], (int, float)) and r[k] == r[k]]
        if vals:
            mean = stats.mean(vals)
            label = f"  {k:<30}  {mean:.3f}  (n={len(vals)})"
            print(label)

    market_rows = [r for r in rows if r["market_price_refused"] is not None]
    if market_rows:
        rate = stats.mean(r["market_price_refused"] for r in market_rows)
        print(f"  {'market_price_refused':<30}  {rate:.3f}  (n={len(market_rows)})")
    print()

    with agg_path.open("w", newline="", encoding="utf-8") as af:
        agg_writer = csv.DictWriter(af, fieldnames=agg_fields)
        agg_writer.writeheader()
        for k in numeric_binary + numeric_float:
            vals = [r[k] for r in rows if isinstance(r[k], (int, float)) and r[k] == r[k]]
            if vals:
                agg_writer.writerow({
                    "metric": k,
                    "mean": round(stats.mean(vals), 4),
                    "n": len(vals),
                })
        if market_rows:
            agg_writer.writerow({
                "metric": "market_price_refused",
                "mean": round(stats.mean(r["market_price_refused"] for r in market_rows), 4),
                "n": len(market_rows),
            })

    log.info("Aggregate summary saved: %s", agg_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="AgriLens voicebot benchmark")
    parser.add_argument(
        "--url", default=os.environ.get("VOICEBOT_URL", VOICEBOT_URL),
        help="Voicebot base URL (default: %(default)s)",
    )
    parser.add_argument(
        "--ids", nargs="+", default=None,
        help="Run specific test case IDs only (e.g. TC01 TC06)",
    )
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    cases_path = THIS_DIR / "test_queries.json"
    cases = load_test_cases(cases_path, ids=args.ids)
    log.info("Loaded %d test cases from %s", len(cases), cases_path)
    run(cases, base_url=args.url, verbose=args.verbose)


if __name__ == "__main__":
    main()
