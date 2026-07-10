"""
The single, common results log that every run (new-pipeline OR legacy
train_v0.py/train_v1.py) appends to.

ml/results_log.csv — one row per (run, crop). Append-only, full history,
machine-readable, complete (every setting used is captured, not just the
headline numbers). This is the only source of truth for "what have I tried
and what happened."

There is no auto-generated report file anymore. When you want something
presentable (e.g. to attach to an email), run `python generate_report.py`
by hand — it reads this whole CSV and uses Gemini to write a clean,
filtered, presentation-ready report from it. See generate_report.py.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ML_ROOT     = Path(__file__).resolve().parents[1]
RESULTS_CSV = ML_ROOT / "results_log.csv"

# Every column we always fill in directly, plus "config_json" which holds the
# COMPLETE config used for that run (full fidelity — anything not pulled out
# into its own column is still recoverable from here).
COLUMNS = [
    "run_id", "date", "pipeline", "experiment_name",
    "model_type", "data_settings", "model_settings",
    "label_unit", "crop", "target_col",
    "n_rows", "n_features",
    "cv_r2", "cv_r2_std", "cv_rmse", "cv_mae",
    "label_mean", "label_std",
    "model_file", "run_folder", "config_json", "notes",
]


def _ensure_header():
    if not RESULTS_CSV.exists():
        with open(RESULTS_CSV, "w", newline="") as f:
            csv.DictWriter(f, fieldnames=COLUMNS).writeheader()
        return
    # Guard against silently appending new-schema rows under an old header
    # (this happened once — schema changed but the existing file's header didn't).
    existing_header = RESULTS_CSV.read_text().splitlines()[0].split(",")
    if existing_header != COLUMNS:
        raise RuntimeError(
            f"{RESULTS_CSV} has an outdated header (columns changed since this file "
            "was created). Back it up / rename it, then re-run — a fresh file with "
            "the current header will be created. Refusing to append mismatched rows."
        )


def _existing_experiment_crop_keys() -> set[tuple[str, str]]:
    """Return (experiment_name, crop) pairs already recorded in results_log.csv."""
    if not RESULTS_CSV.exists():
        return set()
    with open(RESULTS_CSV, newline="") as f:
        reader = csv.DictReader(f)
        return {(row["experiment_name"], row["crop"]) for row in reader}


def append_rows(rows: list[dict]) -> None:
    """Append rows to results_log.csv.

    Skips any row whose (experiment_name, crop) pair is already present — so
    re-running the same named experiment a second time won't create duplicates.
    If you intentionally want to overwrite a previous run's results (e.g. after
    changing hyperparameters but keeping the same name), rename the experiment
    first or delete the old rows from results_log.csv by hand.
    """
    _ensure_header()
    existing = _existing_experiment_crop_keys()
    new_rows = [
        r for r in rows
        if (r.get("experiment_name", ""), r.get("crop", "")) not in existing
    ]
    if not new_rows:
        print(
            "⚠  results_log.csv already contains rows for this experiment — "
            "nothing written. Rename the experiment in config.json to log a new run."
        )
        return
    with open(RESULTS_CSV, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        for r in new_rows:
            writer.writerow({c: r.get(c, "") for c in COLUMNS})


def append_new_pipeline_run(
    run_id: str, date_str: str, config: dict, results: list[dict], run_folder: str,
) -> None:
    """
    config is the FULL single config.json dict (name, description, data, model,
    target_template) — exactly what's in the run's config_used.json snapshot.
    """
    # label_unit: kg/ha for yield, pct_points for area_share. Config can also
    # set it explicitly (config["label_unit"]) to override.
    default_unit = "pct_points" if config.get("data", {}).get("label") == "area_share" else "kg/ha"
    label_unit = config.get("label_unit", default_unit)

    rows = []
    for r in results:
        if r.get("skipped"):
            continue
        rows.append({
            "run_id": run_id, "date": date_str, "pipeline": "config_pipeline",
            "experiment_name": config.get("name", ""),
            "model_type": config.get("model", {}).get("type", ""),
            "data_settings": json.dumps(config.get("data", {})),
            "model_settings": json.dumps(config.get("model", {})),
            "label_unit": label_unit,
            "crop": r["crop"], "target_col": r.get("target_col", ""),
            "n_rows": r["n_rows"], "n_features": r.get("n_features", ""),
            "cv_r2": r["cv_r2"], "cv_r2_std": r.get("cv_r2_std", ""),
            "cv_rmse": r["cv_rmse"], "cv_mae": r["cv_mae"],
            "label_mean": r["label_mean"], "label_std": r.get("label_std", ""),
            "model_file": r["model_file"], "run_folder": run_folder,
            "config_json": json.dumps(config), "notes": "",
        })
    append_rows(rows)


def append_legacy_run(
    run_id: str, date_str: str, version: str, legacy_json: dict, run_folder: str,
) -> None:
    """DEPRECATED — train_v0.py/train_v1.py are retired (see VERSIONS.md), so
    nothing calls this anymore. Kept only in case an old training_results_v*.json
    ever needs folding into results_log.csv by hand."""
    label = legacy_json.get("label", "")
    is_yield = "yield" in label
    unit = "kg/ha" if is_yield else "pct_points"
    # Legacy scripts don't have a config dict — synthesize a minimal one so the
    # config_json column is still populated and consistent with the new pipeline.
    synthetic_config = {
        "pipeline": f"legacy_{version}",
        "script": f"train_{version}.py",
        "label": label,
        "note": legacy_json.get("note", ""),
    }
    rows = []
    for r in legacy_json.get("results", []):
        rows.append({
            "run_id": run_id, "date": date_str, "pipeline": f"legacy_{version}",
            "experiment_name": f"legacy_{version}",
            "model_type": legacy_json.get("model_type", legacy_json.get("model", version)),
            "data_settings": json.dumps({"script": f"train_{version}.py"}),
            "model_settings": json.dumps({k: v for k, v in legacy_json.items()
                                           if k not in ("results", "features")}),
            "label_unit": unit,
            "crop": r["crop"], "target_col": r.get("target", ""),
            "n_rows": r.get("n_rows", ""),
            "n_features": len(legacy_json.get("features", [])),
            "cv_r2": r.get("cv_r2", ""), "cv_r2_std": r.get("cv_r2_std", ""),
            "cv_rmse": r.get("cv_rmse_kgha", r.get("cv_rmse_ppt", "")),
            "cv_mae": r.get("cv_mae_kgha", r.get("cv_mae_ppt", "")),
            "label_mean": r.get("label_mean_kgha", r.get("label_mean_pct", "")),
            "label_std": r.get("label_std_kgha", ""),
            "model_file": r.get("model_file", ""), "run_folder": run_folder,
            "config_json": json.dumps(synthetic_config),
            "notes": legacy_json.get("note", ""),
        })
    append_rows(rows)
