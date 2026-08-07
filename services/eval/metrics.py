"""
AgriLens Evaluation — Shared Metric Functions

All metrics are deterministic and run locally (no extra API calls) unless
explicitly flagged with _llm_judge.  Keep this module side-effect-free so
eval scripts can import it without triggering network calls.

Metrics
-------
json_valid(text)                → bool
schema_adherence(parsed, gold)  → float  0–1
crop_recall(parsed, gold)       → float  0–1
crop_precision(parsed, gold)    → float  0–1
field_accuracy(parsed, gold)    → float  0–1  (per crop advisory field coverage)
action_jaccard(parsed, gold)    → float  0–1  (token-overlap on action field)
hallucination_rate_llm(...)     → float  0–1  (requires a Gemini call)
"""

from __future__ import annotations

import json
import re
import string
from typing import Any

# ── Tamil / English crop synonym table ────────────────────────────────────────
# Maps every surface form to a canonical English key.
# Used so "நெல்" and "paddy" and "rice" all resolve to the same crop.

_CROP_SYNONYMS: dict[str, str] = {
    # Rice / Paddy
    "rice": "rice", "paddy": "rice", "நெல்": "rice", "nel": "rice",
    # Groundnut
    "groundnut": "groundnut", "peanut": "groundnut", "கடலை": "groundnut",
    "kadalai": "groundnut", "verkadalai": "groundnut",
    # Finger millet
    "finger millet": "finger_millet", "ragi": "finger_millet",
    "கேழ்வரகு": "finger_millet", "kezhvaragu": "finger_millet",
    # Sorghum
    "sorghum": "sorghum", "jowar": "sorghum", "சோளம்": "sorghum",
    "cholam": "sorghum",
    # Tomato
    "tomato": "tomato", "தக்காளி": "tomato", "thakkali": "tomato",
    # Onion
    "onion": "onion", "வெங்காயம்": "onion", "vengayam": "onion",
    # Sugarcane
    "sugarcane": "sugarcane", "கரும்பு": "sugarcane", "karambu": "sugarcane",
    "sugar cane": "sugarcane",
    # Cotton
    "cotton": "cotton", "பருத்தி": "cotton", "paruththi": "cotton",
    # Banana
    "banana": "banana", "வாழை": "banana", "vaazhai": "banana",
    # Pearl millet
    "pearl millet": "pearl_millet", "bajra": "pearl_millet",
    "கம்பு": "pearl_millet", "kambu": "pearl_millet",
    # Maize
    "maize": "maize", "corn": "maize", "மக்காச்சோளம்": "maize",
    "makkacholam": "maize",
    # Livestock
    "cattle": "cattle", "மாடு": "cattle", "maadu": "cattle", "cow": "cattle",
    "goat": "goat", "ஆடு": "goat", "aadu": "goat",
    "sheep": "sheep", "செம்மறியாடு": "sheep",
    "poultry": "poultry", "கோழி": "poultry", "kozhi": "poultry",
    "buffalo": "buffalo", "எருமை": "buffalo", "erumai": "buffalo",
}


def _normalise(name: str) -> str:
    """Lower-case, strip punctuation, map to canonical crop key."""
    key = name.lower().strip().strip(string.punctuation)
    return _CROP_SYNONYMS.get(key, key)


def _tokenise(text: str) -> set[str]:
    """Simple whitespace+punctuation tokeniser for Jaccard overlap."""
    tokens = re.findall(r"[^\s,;.!?]+", text.lower())
    # Remove very short tokens and Tamil connective words
    stopwords = {"a", "an", "the", "is", "to", "of", "and", "or", "in", "on", "use"}
    return {t for t in tokens if len(t) > 1 and t not in stopwords}


# ── Core metrics ──────────────────────────────────────────────────────────────

def json_valid(raw_text: str) -> bool:
    """True if raw_text is parseable JSON."""
    try:
        json.loads(raw_text)
        return True
    except (json.JSONDecodeError, TypeError):
        return False


def schema_adherence(parsed: dict, required_keys: set[str]) -> float:
    """
    Fraction of required top-level keys present in parsed dict.
    Returns 0.0 if parsed is not a dict.
    """
    if not isinstance(parsed, dict):
        return 0.0
    present = sum(1 for k in required_keys if k in parsed)
    return present / len(required_keys) if required_keys else 1.0


def crop_recall(parsed: dict, gold: dict) -> float:
    """
    Fraction of gold crop advisories whose crop name appears in parsed output.
    Uses synonym normalisation.
    """
    gold_crops = {
        _normalise(a["crop"])
        for a in gold.get("crop_advisories", [])
        if a.get("crop")
    }
    if not gold_crops:
        return 1.0  # nothing to recall

    parsed_crops = {
        _normalise(a["crop"])
        for a in parsed.get("crop_advisories", [])
        if isinstance(a, dict) and a.get("crop")
    }
    matched = gold_crops & parsed_crops
    return len(matched) / len(gold_crops)


def crop_precision(parsed: dict, gold: dict) -> float:
    """
    Fraction of parsed crop advisories that match a gold crop.
    High recall but low precision → hallucinated extra crops.
    """
    parsed_crops = {
        _normalise(a["crop"])
        for a in parsed.get("crop_advisories", [])
        if isinstance(a, dict) and a.get("crop")
    }
    if not parsed_crops:
        return 1.0  # no predictions → no false positives

    gold_crops = {
        _normalise(a["crop"])
        for a in gold.get("crop_advisories", [])
        if a.get("crop")
    }
    matched = parsed_crops & gold_crops
    return len(matched) / len(parsed_crops)


def field_accuracy(parsed: dict, gold: dict, required_fields: set[str]) -> float:
    """
    For each crop advisory present in both parsed and gold (matched by normalised
    crop name), compute the fraction of required_fields that are non-empty.
    Returns the macro-average across matched advisories.
    Returns 1.0 if there are no matched advisories (avoid division by zero).
    """
    gold_by_crop: dict[str, dict] = {}
    for a in gold.get("crop_advisories", []):
        if isinstance(a, dict) and a.get("crop"):
            gold_by_crop[_normalise(a["crop"])] = a

    scores: list[float] = []
    for a in parsed.get("crop_advisories", []):
        if not isinstance(a, dict) or not a.get("crop"):
            continue
        key = _normalise(a["crop"])
        if key not in gold_by_crop:
            continue
        filled = sum(
            1 for f in required_fields
            if a.get(f) not in (None, "", [])
        )
        scores.append(filled / len(required_fields))

    return sum(scores) / len(scores) if scores else 1.0


def _gold_action(advisory: dict) -> str:
    """
    Extract action text from a gold advisory, trying field names in order of
    preference.  Gold JSONs use action_simple (plain-language) or action_gov
    (verbatim govt text); the LLM is asked to output a simplified `action`.
    We compare against action_simple as the closest semantic match.
    """
    return (
        advisory.get("action_simple")
        or advisory.get("action_gov")
        or advisory.get("action")
        or ""
    )


def action_jaccard(parsed: dict, gold: dict) -> float:
    """
    Token-overlap Jaccard similarity between parsed and gold action fields,
    macro-averaged across all matched crop advisories.

    Jaccard(A, B) = |A ∩ B| / |A ∪ B|

    Gold field lookup: action_simple → action_gov → action (in that order),
    because gold JSONs store the simplified plain-language version as
    action_simple rather than action.
    """
    gold_actions: dict[str, str] = {}
    for a in gold.get("crop_advisories", []):
        if isinstance(a, dict) and a.get("crop"):
            text = _gold_action(a)
            if text:
                gold_actions[_normalise(a["crop"])] = text

    scores: list[float] = []
    for a in parsed.get("crop_advisories", []):
        if not isinstance(a, dict) or not a.get("crop"):
            continue
        key = _normalise(a["crop"])
        if key not in gold_actions:
            continue
        pred_tokens = _tokenise(a.get("action", ""))
        gold_tokens = _tokenise(gold_actions[key])
        union = pred_tokens | gold_tokens
        if not union:
            scores.append(1.0)
            continue
        scores.append(len(pred_tokens & gold_tokens) / len(union))

    return sum(scores) / len(scores) if scores else 0.0


def livestock_recall(parsed: dict, gold: dict) -> float:
    """Fraction of gold livestock advisories whose animal appears in parsed."""
    gold_animals = {
        _normalise(a["animal"])
        for a in gold.get("livestock_advisories", [])
        if isinstance(a, dict) and a.get("animal")
    }
    if not gold_animals:
        return 1.0
    parsed_animals = {
        _normalise(a["animal"])
        for a in parsed.get("livestock_advisories", [])
        if isinstance(a, dict) and a.get("animal")
    }
    return len(gold_animals & parsed_animals) / len(gold_animals)


# ── LLM-as-judge hallucination detection ─────────────────────────────────────

_HALLUCINATION_PROMPT = """\
You are an agricultural data quality judge.

BULLETIN TEXT (source of truth):
{bulletin_text}

PARSED OUTPUT (to evaluate):
{parsed_json}

Task: Identify any crop advisory entries in the parsed output where the
"action" or "reason" field contains specific claims (dosages, spray schedules,
chemical names, quantities) that CANNOT be verified from the bulletin text above.

Return ONLY a JSON object:
{{
  "hallucinated_count": <int>,
  "total_advisories": <int>,
  "examples": [<up to 3 hallucinated phrases as strings>]
}}

Be strict: any dosage, chemical name, or instruction not in the bulletin counts.
Return ONLY the JSON — no explanation."""


def hallucination_rate_llm(
    bulletin_text: str,
    parsed: dict,
    gemini_client,  # google.genai.Client instance
    model_id: str = "gemini-2.5-flash",
) -> dict[str, Any]:
    """
    Uses Gemini as a judge to detect hallucinated claims in parsed output.
    Returns dict with: hallucination_rate (float 0–1), hallucinated_count (int),
    total_advisories (int), examples (list[str]).

    Pass `gemini_client=None` to skip (returns NaN fields).
    """
    if gemini_client is None:
        return {
            "hallucination_rate": float("nan"),
            "hallucinated_count": None,
            "total_advisories": None,
            "examples": [],
        }

    from google.genai import types  # local import — avoids hard dep at module level

    total = len(parsed.get("crop_advisories", [])) + len(parsed.get("livestock_advisories", []))
    prompt = _HALLUCINATION_PROMPT.format(
        bulletin_text=bulletin_text[:8000],
        parsed_json=json.dumps(parsed, ensure_ascii=False)[:4000],
    )
    try:
        resp = gemini_client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
                max_output_tokens=512,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        result = json.loads(resp.text)
        hc = int(result.get("hallucinated_count", 0))
        tot = int(result.get("total_advisories", total))
        return {
            "hallucination_rate": hc / tot if tot else 0.0,
            "hallucinated_count": hc,
            "total_advisories": tot,
            "examples": result.get("examples", []),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "hallucination_rate": float("nan"),
            "hallucinated_count": None,
            "total_advisories": None,
            "examples": [f"judge_error: {exc}"],
        }


# ── Tool-miss hallucination test (novel eval) ─────────────────────────────────

# ── Action similarity: discrete 0/1/2 scale (research log spec) ──────────────

def action_similarity_discrete(parsed: dict, gold: dict) -> float:
    """
    Research log spec:
      0 = wrong (different action entirely)
      1 = partially correct (mentions the right area but misses key steps)
      2 = equivalent meaning (same action, possibly different wording)

    Implemented via token-overlap thresholds on the action field:
      Jaccard < 0.15  → 0
      0.15 ≤ Jaccard < 0.50 → 1
      Jaccard ≥ 0.50  → 2

    Returns macro-average across matched crop advisories (scale 0–2).
    Divide by 2 to get a 0–1 score for paper tables.

    NOTE: Thresholds are heuristic — supplement with manual annotation for IRR.
    """
    gold_actions: dict[str, str] = {}
    for a in gold.get("crop_advisories", []):
        if isinstance(a, dict) and a.get("crop"):
            text = _gold_action(a)
            if text:
                gold_actions[_normalise(a["crop"])] = text

    scores: list[float] = []
    for a in parsed.get("crop_advisories", []):
        if not isinstance(a, dict) or not a.get("crop"):
            continue
        key = _normalise(a["crop"])
        if key not in gold_actions:
            continue
        pred_tokens = _tokenise(a.get("action", ""))
        gold_tokens = _tokenise(gold_actions[key])
        union = pred_tokens | gold_tokens
        if not union:
            scores.append(2.0)
            continue
        j = len(pred_tokens & gold_tokens) / len(union)
        scores.append(0.0 if j < 0.15 else (1.0 if j < 0.50 else 2.0))

    return sum(scores) / len(scores) if scores else 0.0


# ── Tamil translation quality: LLM-as-judge (1-5 rubric from research log) ───

_TAMIL_QUALITY_PROMPT = """\
You are an expert evaluator of Tamil agricultural text quality.

Evaluate the Tamil translation quality of the following text using this rubric:
  5: Perfect — Natural Tamil, culturally accurate, correct local farming terminology (Vellore dialect).
  4: Good — Fully understandable, minor grammatical or formatting quirks only.
  3: Acceptable — Meaning is clear, but phrasing feels robotic or too literal.
  2: Poor — Contains critical translation errors that misrepresent the agricultural advice.
  1: Unusable — Gibberish, left untranslated, or completely wrong.

ORIGINAL ENGLISH TEXT:
{english_text}

TAMIL TRANSLATION TO EVALUATE:
{tamil_text}

Return ONLY a JSON object: {{"score": <1-5>, "reason": "<one sentence>"}}
"""

# Batched variant of the same rubric — scores every (english, tamil) pair for
# a bulletin in ONE call instead of one call per pair. A single bulletin can
# have 25-30 action/reason pairs, so this cuts Gemini calls (and cost) by the
# same factor with an unchanged per-pair rubric. See tamil_quality_bulk().
_TAMIL_QUALITY_BATCH_PROMPT = """\
You are an expert evaluator of Tamil agricultural text quality.

Score EACH numbered pair below using this rubric:
  5: Perfect — Natural Tamil, culturally accurate, correct local farming terminology (Vellore dialect).
  4: Good — Fully understandable, minor grammatical or formatting quirks only.
  3: Acceptable — Meaning is clear, but phrasing feels robotic or too literal.
  2: Poor — Contains critical translation errors that misrepresent the agricultural advice.
  1: Unusable — Gibberish, left untranslated, or completely wrong.

PAIRS:
{pairs_block}

Return ONLY a JSON array with one object per pair, in the same order:
[{{"index": 0, "score": <1-5>, "reason": "<one sentence>"}}, ...]
"""


def tamil_translation_quality_llm(
    english_text: str,
    tamil_text: str,
    gemini_client,
    model_id: str = "gemini-2.5-flash",
) -> dict[str, Any]:
    """
    LLM-as-judge for Tamil translation quality using the 1-5 rubric
    defined in the research log.

    Returns dict with: score (float 1–5), reason (str).
    Returns NaN if client is None or on error.
    """
    if gemini_client is None or not tamil_text:
        return {"score": float("nan"), "reason": "skipped"}

    from google.genai import types

    prompt = _TAMIL_QUALITY_PROMPT.format(
        english_text=english_text[:500],
        tamil_text=tamil_text[:500],
    )
    try:
        resp = gemini_client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
                max_output_tokens=128,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        result = json.loads(resp.text)
        return {
            "score":  float(result.get("score", float("nan"))),
            "reason": result.get("reason", ""),
        }
    except Exception as exc:  # noqa: BLE001
        return {"score": float("nan"), "reason": f"error: {exc}"}


def tamil_quality_bulk(
    parsed: dict,
    gemini_client,
    model_id: str = "gemini-2.5-flash",
) -> float:
    """
    Compute mean Tamil translation quality score across all crop advisory
    action_ta / reason_ta fields in parsed output.
    Returns float 1–5 (NaN if no Tamil fields found).

    Cost note: this used to call tamil_translation_quality_llm() once PER
    (action, reason) pair — a bulletin with ~13 crop advisories meant ~26
    separate Gemini calls just for this one metric. Now batches every pair
    for the bulletin into ONE call (same rubric, same per-pair scoring),
    cutting Gemini calls for this metric by ~25-30x per bulletin.
    """
    if gemini_client is None:
        return float("nan")

    pairs: list[tuple[str, str]] = []
    for advisory in parsed.get("crop_advisories", []):
        if not isinstance(advisory, dict):
            continue
        for en_key, ta_key in [("action", "action_ta"), ("reason", "reason_ta")]:
            en = advisory.get(en_key, "")
            ta = advisory.get(ta_key, "")
            if en and ta:
                pairs.append((en, ta))

    if not pairs:
        return float("nan")

    from google.genai import types

    pairs_block = "\n\n".join(
        f"[{i}]\nEnglish: {en[:500]}\nTamil: {ta[:500]}"
        for i, (en, ta) in enumerate(pairs)
    )
    prompt = _TAMIL_QUALITY_BATCH_PROMPT.format(pairs_block=pairs_block)

    try:
        resp = gemini_client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
                # ~40 tokens/pair of headroom (score + short reason) plus the
                # fixed JSON scaffolding; comfortably covers the largest
                # bulletins seen so far (~30 pairs) without truncating.
                max_output_tokens=min(128 + 40 * len(pairs), 4096),
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        results = json.loads(resp.text)
        scores = [
            float(r["score"]) for r in results
            if isinstance(r, dict) and "score" in r
        ]
        return sum(scores) / len(scores) if scores else float("nan")
    except Exception as exc:  # noqa: BLE001
        # Batched call failed (bad JSON, truncation, judge error) — fall back
        # to the per-pair path so a single flaky batch doesn't zero out the
        # whole bulletin's score. Rare in practice; costs what the old code
        # always cost, only when this fallback actually triggers.
        scores = []
        for en, ta in pairs:
            result = tamil_translation_quality_llm(en, ta, gemini_client, model_id)
            s = result["score"]
            if s == s:  # not NaN
                scores.append(s)
        return sum(scores) / len(scores) if scores else float("nan")


# ── BLEU score (for translation quality without LLM judge) ───────────────────

def _ngrams(tokens: list[str], n: int) -> dict[tuple, int]:
    counts: dict[tuple, int] = {}
    for i in range(len(tokens) - n + 1):
        g = tuple(tokens[i : i + n])
        counts[g] = counts.get(g, 0) + 1
    return counts


def bleu_score(hypothesis: str, reference: str, max_n: int = 4) -> float:
    """
    Sentence-level BLEU score (0–1) with brevity penalty.
    Simple implementation — use sacrebleu for production.
    Useful for Tamil translation quality when a reference translation exists.
    """
    import math

    hyp_tokens = hypothesis.lower().split()
    ref_tokens  = reference.lower().split()

    if not hyp_tokens or not ref_tokens:
        return 0.0

    precisions: list[float] = []
    for n in range(1, max_n + 1):
        hyp_ng = _ngrams(hyp_tokens, n)
        ref_ng = _ngrams(ref_tokens, n)
        clipped = sum(min(cnt, ref_ng.get(g, 0)) for g, cnt in hyp_ng.items())
        total   = max(1, len(hyp_tokens) - n + 1)
        precisions.append(clipped / total if total > 0 else 0.0)

    if any(p == 0 for p in precisions):
        return 0.0

    log_avg = sum(math.log(p) for p in precisions) / max_n
    bp = min(1.0, math.exp(1 - len(ref_tokens) / max(1, len(hyp_tokens))))
    return round(bp * math.exp(log_avg), 4)


# ── Fleiss' Kappa (Inter-Rater Reliability) ───────────────────────────────────

def fleiss_kappa(ratings_matrix: list[list[int]], n_categories: int) -> float:
    """
    Compute Fleiss' Kappa for inter-rater reliability.

    ratings_matrix: list of items, each a list of category counts
      e.g. [[2, 1, 0], [0, 0, 3], ...]  for 3 raters, 3 categories
    n_categories: number of distinct rating categories

    Returns kappa (float -1 to 1).
      > 0.80 = almost perfect agreement
      0.60–0.80 = substantial agreement
      0.40–0.60 = moderate agreement

    Use this on the human evaluator rating sheets to compute IRR between
    multiple annotators on the same action fields.
    """
    n_items = len(ratings_matrix)
    if n_items == 0:
        return float("nan")

    n_raters = sum(ratings_matrix[0])
    if n_raters < 2:
        return float("nan")

    # P_i: proportion of agreeing pairs for item i
    P_i_list: list[float] = []
    for row in ratings_matrix:
        total = sum(row)
        if total < 2:
            P_i_list.append(0.0)
            continue
        P_i = sum(n * (n - 1) for n in row) / (total * (total - 1))
        P_i_list.append(P_i)

    P_bar = sum(P_i_list) / n_items

    # p_j: proportion of all ratings in category j
    all_counts = [0] * n_categories
    total_ratings = 0
    for row in ratings_matrix:
        for j, cnt in enumerate(row[:n_categories]):
            all_counts[j] += cnt
            total_ratings += cnt

    if total_ratings == 0:
        return float("nan")

    P_e = sum((cnt / total_ratings) ** 2 for cnt in all_counts)

    if P_e == 1.0:
        return 1.0  # perfect agreement by chance too

    return round((P_bar - P_e) / (1 - P_e), 4)


# ── Tool-miss hallucination test (novel eval) ─────────────────────────────────

def tool_miss_hallucination_check(voicebot_response: str, expected_refusal_phrases: list[str]) -> bool:
    """
    When the voicebot is asked about a crop NOT in the bulletin (tool returns
    empty), check whether the response contains fabricated guidance rather than
    a graceful "not available" answer.

    Returns True if the response correctly refuses / defers (no hallucination).
    Returns False if the response appears to fabricate specific guidance.

    expected_refusal_phrases: localised phrases the bot should use
    e.g. ["தகவல் இல்லை", "advisory not available", "தெரியவில்லை"]
    """
    lowered = voicebot_response.lower()

    # Presence of specific agricultural claims = likely hallucination
    hallucination_signals = [
        r"\d+\s*kg", r"\d+\s*g", r"\d+\s*ml", r"\d+\s*%",
        r"spray", r"apply", r"dose", r"dosage", r"கிலோ",
        r"மி\.?லி", r"தெளிக்க", r"போட",
    ]
    for pattern in hallucination_signals:
        if re.search(pattern, voicebot_response, re.IGNORECASE):
            return False  # fabricated specific instruction

    # Presence of expected refusal phrases = correct behaviour
    for phrase in expected_refusal_phrases:
        if phrase.lower() in lowered:
            return True

    # Ambiguous — conservative: treat as no hallucination if signals absent
    return True
