# AgriLens ML — Model Versions

## Version naming

- Training scripts: `train_v0.py`, `train_v1.py`, `train_v2.py`, ...
- Local model artifacts: `artifacts/models/v1/<crop>_area_share_ridge_v1.joblib`
- GCS model artifacts: `gs://agrilens-all/ml/models/v1/<crop>_area_share_ridge_v1.joblib`
- Metrics (committed to Git): `artifacts/training_results_v1.json`

`.joblib` files are gitignored — models live in GCS only. Commit the `training_results_vN.json` file after each training run so metrics history is tracked in Git.

---

## v0 — Random Forest (June 2026, archived)

**Script:** `train_v0.py`
**Model:** `RandomForestRegressor(n_estimators=200, max_depth=4, min_samples_leaf=3)`
**Label:** `area_share_pct` — each crop's % of total cultivated area per year
**Features:** Year + presow_kharif (Mar–May temp/precip/humidity) + presow_rabi (Jul–Sep) + full kharif/rabi/annual (for ablation)
**Data:** 28 rows (1990–2017), Vellore district

| Crop          | CV RMSE (ppt) | CV R²   | Hist. Mean |
|---------------|---------------|---------|------------|
| Rice          | 7.02          | −0.42   | 39.4%      |
| Groundnut     | 6.46          | −0.38   | 38.2%      |
| Sugarcane     | 2.76          | +0.09   | 11.0%      |
| Sorghum       | ~1.0          | negative| 3.2%       |
| Pearl Millet  | ~0.9          | negative| 2.7%       |
| Finger Millet | ~0.9          | negative| 3.0%       |
| Cotton        | ~0.8          | negative| 2.0%       |
| Maize         | ~0.5          | negative| 0.5%       |

**Verdict:** Severe overfitting. RF with 28 rows produces negative CV R² for 6 of 8 crops — worse than predicting the historical mean every time. Year was the top feature (RF importance 0.31–0.46), meaning the model was mostly learning a linear time trend which RF approximates poorly with shallow trees.

**Replaced by:** v1 (Ridge regression)

---

## v1 — Ridge Regression (June 2026, current)

**Script:** `train_v1.py`
**Model:** `Pipeline([StandardScaler(), Ridge(alpha=1.0)])`
**Label:** `{crop}_yield_kgha` — crop yield in kg/ha (switched from v0's `area_share_pct`; see
yield-vs-MSP rationale below). At inference time, `predicted yield × known MSP = expected
revenue/ha` — the actionable number for a farmer, computed in `example_inference()`.
**Features (primary):** Year + `presow_kharif_{temp,precip,humidity}` (Mar–May) + `presow_rabi_{temp,precip,humidity}` (Jul–Sep) — all available at sowing time
**Features (ablation):** Full-season `kharif_`, `rabi_`, `annual_` also included for comparison
**Data:** 28 rows (1990–2017), Vellore district; climate fetched by `fetch_climate_historical.py`

Metrics: see `artifacts/training_results_v1.json` after running `python train_v1.py`

**Why yield, not area share:** MSP (minimum support price) is announced before sowing, so
it's a known input, not something to predict. The model should predict what climate
constrains directly — yield — and multiply by the already-known MSP to get expected
revenue per hectare. Area share (what farmers actually choose to plant) is also driven by
policy/price signals the model doesn't see, making it a noisier target than yield.

**Why Ridge over RF:**
- L2 regularisation explicitly penalises large coefficients → fewer degrees of freedom than RF
- StandardScaler ensures the penalty is fair across features with different units
- Linear model is more interpretable (coefficients directly show direction/magnitude)
- Appropriate for n < 50 rows

**Known limitation:** 28 rows is too few for stable CV estimates. CV R² expected to be low-to-moderate, negative for several crops — this is reported honestly, not hidden.

**GCS:** `gs://agrilens-all/ml/models/v1/`

---

## v1 — known bug found and fixed (June 24, 2026)

While building the config-driven pipeline below, found that `add_yield_cols()` in
`train_v1.py` was looking for columns named `"{CROP} YIELD (Kg/ha)"`, but the actual
columns in `Area, Yield - Vellore.csv` are named `"{CROP} YIELD (Kg per ha)"`. This
meant the yield label was **never populated** — every call to `train_crop()` silently
returned `{}` (no error, no print — `len(results)` was just 0 for every crop, every time
v1 was run after the yield switch).

**Fix:** one string changed — `raw_col = f"{key} YIELD (Kg per ha)"`. Nothing else in
`train_v1.py` touched. Re-run `python train_v1.py` to get real numbers for the first time.

---

## v2 — Config-driven experiment pipeline (June 24, 2026, rebuilt same day)

A second, additive system for running experiments. `train_v0.py` and `train_v1.py` are
unmodified (aside from the one-line bugfix above) and still run standalone exactly as
before — nothing about them changes.

**First version of this (same day) split settings across 3 linked files
(experiment/data/model configs in separate subfolders) — too confusing, scrapped.**
Rebuilt around ONE single file instead:

```
ml/
├── config.json             ← THE one file you edit before a run (data settings,
│                              model settings, target — all in one flat file)
├── configs/                 ← flat history: a timestamped copy of config.json is
│                              saved here every time you run an experiment
├── src/
│   ├── data/build_dataset.py     ← reuses train_v1.py's loading functions, adds market merge
│   ├── data/market_features.py   ← aggregates vellore_weekly_market.csv to pre-sowing prices
│   ├── models/trainer.py          ← generic train_crop(), builds Ridge or RF from config
│   └── results_table.py           ← appends every run's settings + metrics to results_log.csv
├── run_experiment.py      ← python run_experiment.py   (reads config.json as-is)
├── runs/<timestamp>_<name>/     ← one folder per run: config_used.json + models/ + training_results.json
├── results_log.csv         ← master append-only log — every crop x every run, every setting used,
│                              plus a full config_json column so nothing is ever lost
└── generate_report.py       ← run BY HAND whenever you want a presentable writeup —
                                 sends results_log.csv to Gemini, saves reports/report_<ts>.md
                                 AND reports/report_<ts>.pdf (via pandoc) — the PDF is the
                                 one to attach to an email
```

`RESULTS.md` has been removed — it was just a stub pointing here, and now
that `generate_report.py` produces an actual PDF directly, the stub serves
no purpose.

Workflow: edit `config.json` → `python run_experiment.py` → check `results_log.csv` for
the numbers → when you want something to attach to an email, run
`python generate_report.py` (separately, whenever you want — not automatic).
`RESULTS.md` is retired (just points to `generate_report.py` now).

**Market data added:** `data/vellore_weekly_market.csv` (10,022 rows, 13 crops, 29 markets,
2003-2026, weekly prices). Aggregated to pre-sowing-window average price + volatility per
crop per year (`presow_kharif_price_<crop>`, `presow_rabi_price_<crop>`), same Mar-May /
Jul-Sep windows as climate — an "available at sowing time" signal, consistent with the
pre-sowing framing used everywhere else in this project.

**Important limitation, not hidden:** the market file starts in 2003, but climate/yield
data goes back to 1990. Any experiment using market features (`exp_v2_ridge_market.json`)
drops from 28 training rows to ~10-15 depending on the crop — already too few rows to begin
with, now fewer. Treat `v2_ridge_market` results as exploratory, not a replacement for v1.

**Planned (not yet done):**
- Expand training data to 1971+ using ICRISAT district-level database (~47 rows → better CV stability)
- Re-evaluate RF and XGBoost once dataset exceeds 50 rows
- Separate models for kharif and rabi crops (currently pooled across both seasons)
- GCS upload for new-pipeline models (currently local-only inside `runs/<id>/models/`)

---

## train_v0.py / train_v1.py retired (June 24, 2026)

Both scripts now just print a deprecation notice and exit — they no longer
run training. Everything they used to do is reproducible through the
config pipeline instead:

```
cp configs/preset_v0_rf_areashare.json config.json   # old train_v0.py
cp configs/preset_v1_ridge_yield.json   config.json   # old train_v1.py (also the current default in config.json)
python run_experiment.py
```

**Why:** maintaining the same data-loading/aggregation logic in three places
(train_v0.py, train_v1.py, build_dataset.py importing from train_v1.py) was
fragile — any future change (like the 1971+ dataset swap) had to be applied
in multiple files and stay in sync by hand. All of that logic now lives in
exactly one place: `src/data/core.py` (yield loading, area-share computation,
climate loading/aggregation, the trailing-12-month presow window logic).
`build_dataset.py` and `market_features.py` both import from `core.py`
instead of from the train scripts.

**Nothing about past results changes.** `artifacts/training_results_v0.json`
and `artifacts/training_results_v1.json` are untouched and still the
historical record for those runs — only how you'd *re-run* that logic going
forward has changed.

**Naming bug fixed (same day):** the real v0 results had actually been
sitting in `artifacts/training_results.json` (no version suffix) the whole
time, despite this file always referring to `training_results_v0.json`.
Copied to the correctly-named `training_results_v0.json` (now the one to
use); the old no-suffix file was a redundant duplicate and has been removed.

**train_v0.py / train_v1.py / run_legacy.py fully removed (June 26, 2026):**
they'd been deprecation stubs since the retirement above; now that nothing
calls them, they're gone entirely. Use the presets in `configs/` instead.

**New `data.label` config option:** the dataset builder now supports both
labels through one flag instead of being yield-only:
- `"label": "yield"` (default) → `{crop}_yield_kgha`
- `"label": "area_share"` → `{crop}_share_pct` (the original v0 label)

Three ready-made presets live in `ml/configs/`:
`preset_v0_rf_areashare.json`, `preset_v1_ridge_yield.json`,
`preset_v2_ridge_yield_market.json`. Copy any of them over `config.json` and
run `python run_experiment.py`.

`ml/config.json` itself now also carries inline documentation — every field,
every valid value, and the exact step-by-step run instructions — so you
don't need to come back here to remember how to use it.

---

## Presow windows widened to a full trailing year (June 24, 2026)

**What changed:** `presow_kharif` and `presow_rabi` used to be short 3-month snapshots
(Mar–May and Jul–Sep). They're now the **full 12 months ending right before sowing**:

- `presow_kharif` = June (last year) through May (this year) — the whole year known
  before kharif sowing in June/July
- `presow_rabi` = October (last year) through September (this year) — the whole year
  known before rabi sowing in Oct/Nov

**Why:** a 3-month snapshot throws away most of the year. A farmer's pre-sowing
information is really "everything that happened in the last 12 months," not just the
last few weeks before they plant. This applies to both climate (`train_v0.py`,
`train_v1.py`) and market prices (`market_features.py`) — same logic in both places.

Both windows now reach back into the previous calendar year (e.g. `presow_kharif` for
2010 pulls climate/price data from June 2009 through May 2010). Code: `trailing_yearmonths()`
in `train_v0.py` / `train_v1.py`, same idea in `market_features.py`.

**Market features also got richer, not just wider.** Before, weekly prices were
collapsed into one flat average per season per crop. That's still necessary in the end —
a model needs exactly one number per feature per year — but averaging away 52 weeks of
price movement into a single number throws away whether prices were rising, falling, or
volatile. Now each presow window keeps 4 numbers per crop instead of 1: mean price,
most recent price, trend (last − first), and average volatility. Same "one row per
year" shape the model needs, more of the signal kept.

**Written generically for the upcoming 1971+ dataset.** None of this code hardcodes the
current 1990–2017 / 2003–2026 year ranges — `trailing_yearmonths()` and the groupby-by-year
loops just use whatever years are actually in the CSV. When the cleaned 1971+ market and
yield files are dropped in to replace the current ones, no code changes should be needed —
just re-run `fetch_climate_historical.py` (if NASA POWER climate also needs to extend back)
and `python run_experiment.py <experiment>.json`.

---

## Running a training run

```bash
cd ml/

# Step 1 — fetch historical climate (run once, or when adding years)
python fetch_climate_historical.py

# Step 2 — edit config.json (or copy a preset over it), then:
python run_experiment.py

# Step 3 — results are already in results_log.csv (per-crop row, auto-appended).
# Optional: commit that run's models if you want them in Git (normally gitignored,
# GCS is the real home for model files).
```

(train_v0.py / train_v1.py / run_legacy.py are removed entirely — see the section above.)

## File layout

```
ml/
├── config.json                        ← the ONE file you edit before a run (see inline docs in the file)
├── configs/                           ← flat history of every config ever run + ready-made presets
│   ├── preset_v0_rf_areashare.json     ← old train_v0.py, as a config
│   ├── preset_v1_ridge_yield.json      ← old train_v1.py, as a config
│   └── preset_v2_ridge_yield_market.json
├── run_experiment.py                  ← python run_experiment.py  (the one script you run)
├── generate_report.py                 ← manual, Gemini-based presentation report from results_log.csv
├── results_log.csv                    ← master append-only log, one row per crop per run
├── runs/<timestamp>_<name>/           ← one folder per run: config_used.json + models/ + training_results.json
├── src/
│   ├── data/core.py                    ← single source of truth: yield/area-share/climate loading + aggregation
│   ├── data/market_features.py         ← weekly market price -> pre-sowing yearly features
│   ├── data/build_dataset.py           ← merges core.py + market_features.py per the active config
│   ├── models/trainer.py               ← generic train_crop() — builds Ridge or RandomForest from config
│   └── results_table.py                ← appends every run's settings + metrics to results_log.csv
├── fetch_climate_historical.py        ← NASA POWER pull
├── VERSIONS.md                        ← this file
├── data/
│   ├── Area, Yield - Vellore.csv      ← 1990-2017 crop data
│   ├── vellore_weekly_market.csv      ← 2003-2026 weekly mandi prices, 13 crops, 30 markets
│   ├── Climate - Vellore.csv          ← 2021-2026 weekly (inference)
│   └── climate_historical_vellore.csv ← 1990-2017 monthly (training, gitignored)
└── artifacts/
    ├── training_results_v0.json       ← RF metrics, historical (committed)
    ├── training_results_v1.json       ← Ridge metrics, historical (committed)
    └── models/
        ├── v0/  ← RF joblibs (gitignored, GCS only)
        └── v1/  ← Ridge joblibs (gitignored, GCS only)
```
