# Data Requirements — verified sources needed

Every piece of advisory content AgriLens shows must trace to a government or
institutionally verified source. This file lists exactly what data is needed,
what shape it should be in, and where to get it. Items are ordered by priority.

Status legend: ✅ live and verified · ⚠️ present but needs verification · ❌ not yet sourced

---

## 1. ⚠️ `services/voicebot/data/generic_advice.json` — per-entry citations

**What it is:** the hallucination-free fallback the LLM quotes when the daily
bulletin has no answer. It currently cites "TNAU Agritech Portal, ICAR, TNAU
Crop Production Guide 2023" once, globally, in `_meta.source`.

**What's needed:** a `source` field **on every crop, livestock, and general
entry** — exact document + page or URL, e.g.
`"source": "TNAU Crop Production Guide 2023 (Agriculture), p. 214, groundnut varieties"`.
Before the pilot, each quantitative value (seed rates, fertilizer doses,
pesticide names/doses, vaccine schedules) must be checked against that cited
page. A farmer may act on these numbers — a wrong dose is a real-world harm,
and public-repo reviewers will ask "says who?".

**Where:** TNAU Crop Production Guides (agritech.tnau.ac.in), ICAR package of
practices, TANUVAS (livestock — vaccination schedules for PPR, FMD,
Enterotoxaemia), Tamil Nadu Dept. of Agriculture.

### Exact work list for generic_advice.json

**(a) Add to EVERY existing entry** (11 crops, 5 livestock, 6 general topics):

```json
"source":      "TNAU Crop Production Guide 2023 (Agriculture), p. 214",
"source_url":  "https://agritech.tnau.ac.in/agriculture/...",
"verified_on": "2026-07-15"
```

While adding the source, check the entry's quantitative claims against that
page: seed rate, spacing, fertilizer doses (N:P:K), pesticide names + doses,
irrigation stages, vaccine names + timing. Correct anything that doesn't
match; delete anything you can't find a source for — an entry with no source
must not ship.

**(b) Add the 4 missing crops.** Onboarding offers 15 crops but the JSON
covers 11 — farmers who select **brinjal, turmeric, mango, or tamarind**
currently get "no guidance found". Copy an existing crop's structure:

```json
"brinjal": {
  "tamil_name": "கத்திரிக்காய்",
  "vellore_seasons": ["..."],
  "recommended_varieties": ["..."],
  "soil": "...", "seed_rate": "...", "spacing": "...",
  "irrigation": "...", "fertilizer": "...",
  "common_pests": [{"pest": "...", "symptom": "...", "management": "..."}],
  "source": "...", "source_url": "...", "verified_on": "..."
}
```

**(c) Add a top-level `crop_calendar` section** (restores the calendar card
removed from the app as unverified — see item 2 for the shape and sources).

**(d) Optional — `district_stats` section** (restores the removed stats
card): `{"crop", "area_ha", "year", "source"}` rows — see item 3.

**(e) Update `_meta.source`** to "see per-entry sources" once (a) is done.

No code changes are needed for (a), (b), (e) — the backend serves whatever
is in the file. When (c)/(d) data is in, the app cards get wired up (small
code change).

## 2. ❌ Crop calendar for Vellore (removed from the app until sourced)

**What it is:** sowing and harvesting windows per crop (the old Advisories tab
had a hardcoded, unverified table — now deleted).

**Shape:** JSON rows `{crop, crop_ta, sowing_window, harvest_window, season, source}`.
Add as a `crop_calendar` section in `generic_advice.json`; the app and LLM can
then both use it.

**Where:** TNAU Crop Production Guide season tables; "Season and Crop Report,
Tamil Nadu" (Dept. of Economics & Statistics, tn.gov.in — district-wise).

## 3. ❌ Vellore district crop statistics (removed from the app until sourced)

**What it is:** area/production per major crop ("groundnut ~1.2 lakh ha" —
the old numbers were unsourced and possibly stale; deleted).

**Shape:** `{crop, area_ha, year, source}` — must carry the reference year.

**Where:** "Season and Crop Report Tamil Nadu" (annual, district tables) or the
District Statistical Handbook, Vellore (des.tn.gov.in). Note: Vellore was
split (Ranipet, Tirupattur carved out in 2019) — use post-2019 figures.

## 4. ✅ Market prices — LIVE (integrated 2026-07-06)

`get_market_price(commodity)` in `data_sources.py` serves today's official
Agmarknet mandi prices (data.gov.in, Ministry of Agriculture): Vellore
district markets first (APMC + Uzhavar Sandhai), Tamil Nadu-wide fallback,
Tamil/synonym input supported, 30-min cache. Requires the `DATA_GOV_API_KEY`
env var (never committed); without it the bot falls back to redirecting
farmers to agmarknet.gov.in / 1800-180-1551.

## 5. ✅ Weather — Open-Meteo (live), optionally add IMD for "official" status

Live via Open-Meteo (open-meteo.com, free, no key). It's a reputable
aggregator of national weather models but **not an Indian government source**.
If the research write-up needs an official source: IMD's public APIs
(mausam.imd.gov.in / city forecast API) or continue with the IMD agromet
bulletin's own forecast table (already parsed by pdf_pipeline). Open-Meteo is
fine for the pilot; just describe it accurately ("Open-Meteo", not "IMD") —
the code already labels the source correctly.

## 6. ✅ Agromet bulletin — already government data, confirmed running

`services/agromet_scraper` pulls the district bulletin from IMD Agrimet
(imdagrimet.gov.in) every 6 hours via GitHub Actions
(`.github/workflows/agromet_scraper.yml`); `services/pdf_pipeline` parses it
to `processed/vellore/latest.json`. Verified 2026-07-05: bulletin dated
2026-07-03 with a valid forecast window — fresh. `bulletin_date` is shown in
the app, so a stale bulletin is at least visible.

## 6b. ❌ Crop yield / disease-risk prediction (`get_crop_prediction` — the last code stub)

**What it is:** the one remaining stub tool in `data_sources.py` — Gemini can
call it, and it always answers "Crop prediction model is not yet connected."
Harmless (the LLM relays that honestly), but it's dead weight until real.

**What's needed:** either (a) serve the `ml/` experiment models behind an
endpoint and return `{crop, risk_level, expected_yield_range, confidence,
model_version, trained_on}` — only do this when the model is validated well
enough to show farmers; or (b) if the model won't be pilot-ready, remove the
tool declaration so the repo ships no dead stubs. Data to make (a) credible:
historical district yields (Season & Crop Report), daily weather history
(already fetched in `ml/fetch_climate_historical.py`), and mandi prices
(item 4).

## 7. ⚠️ Consent document — must match the app

`AgriLens_Consent_Form_v2_DRAFT.docx` still needs updating to match the in-app consent sheet
(2026-08 rewrite): no audio is stored in any form (not even de-identified) — voice is used for
speech-to-text only, and only the resulting PII-stripped transcript is kept. Sign-up now collects
a username + password only, no phone number or other PII. Do this before the TDU ethics submission.

---

### How the pieces fit (who reads what)

```
IMD Agrimet PDF ──scraper──► GCS raw/ ──pdf_pipeline──► processed/vellore/latest.json
                                                            │
Open-Meteo API ────────────────┐                            │
generic_advice.json (TNAU) ────┤                            │
                               ▼                            ▼
                        voicebot data_sources.py  ◄─────────┘
                               │
              ┌────────────────┴───────────────┐
              ▼                                ▼
       Gemini tool calls                GET /advisories
       (voice/text answers)             (app's Advisories tab)
```
