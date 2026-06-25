"""
AgriLens — Config-driven experiment runner
============================================
This is the ONE script you run for any new model/data experiment.
train_v0.py / train_v1.py / run_legacy.py are retired and removed — every
experiment, old or new, runs through this script + config.json now (see
configs/preset_v0_*.json and preset_v1_*.json to reproduce what those old
scripts used to do).

How it works — ONE config file, not a folder of linked configs:
  1. You edit ml/config.json (the single file at the ml/ root) to set up
     whatever you want to try next: data settings, model settings, target.
  2. You run:  python run_experiment.py
     (with no argument, it just reads ml/config.json as-is right now)
  3. It builds the dataset and trains one model per crop.
  4. It saves a timestamped COPY of that config — exactly as it was when you
     ran it — to two places:
       - configs/<name>_<timestamp>.json   ← flat history of every config
                                              you've ever tried, all in one folder
       - runs/<timestamp>_<name>/config_used.json  ← sits right next to that
                                              run's own models + results
  5. It appends one row PER CROP to results_log.csv (the master history —
     every setting used, plus the metrics, in one append-only CSV).

There is no auto-generated report anymore. Run `python generate_report.py`
by hand whenever you want a clean, presentation-ready writeup of everything
in results_log.csv so far (it uses Gemini to filter and format it).

Usage:
    cd ml/
    python run_experiment.py                       # uses ml/config.json as-is
    python run_experiment.py configs/some_old.json  # re-run an archived config
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT       = Path(__file__).parent
CONFIG     = ROOT / "config.json"          # the one live/working config
CONFIGS    = ROOT / "configs"              # flat archive of every config ever run
RUNS_DIR   = ROOT / "runs"

sys.path.insert(0, str(ROOT))
from src.data import build_dataset            # noqa: E402
from src.data import core                     # noqa: E402
from src.models import trainer                # noqa: E402
from src import results_table                 # noqa: E402


def load_json(path: Path) -> dict:
    return json.loads(path.read_text())


def run(config_path: Path):
    if not config_path.exists():
        print(f"✗ Config not found: {config_path}")
        sys.exit(1)

    config = load_json(config_path)
    name   = config.get("name", "unnamed")

    now     = dt.datetime.now()
    run_id  = f"{now:%Y%m%d_%H%M%S}_{name}"
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    models_dir = run_dir / "models"

    # Snapshot the exact config used, in both places — this is what makes
    # the run reproducible later. Just one file each, no subfolders.
    CONFIGS.mkdir(parents=True, exist_ok=True)
    archived_config_path = CONFIGS / f"{name}_{now:%Y%m%d_%H%M%S}.json"
    archived_config_path.write_text(json.dumps(config, indent=2))
    (run_dir / "config_used.json").write_text(json.dumps(config, indent=2))

    print("=" * 60)
    print("AgriLens — run_experiment.py")
    print(f"  Experiment: {name}")
    print(f"  Config:     {config_path}")
    print(f"  Run folder: runs/{run_id}/")
    print(f"  Archived:   configs/{archived_config_path.name}")
    print("=" * 60)

    df, base_feature_cols, crop_market_cols, meta = build_dataset.build(
        config.get("data", {}), ROOT / "data"
    )
    print(f"\nDataset: {meta['n_rows_total']} rows, years {meta['year_min']}-{meta['year_max']}, "
          f"climate={meta['has_climate']}, market={meta['use_market']}")
    print(f"Base feature cols ({len(base_feature_cols)}): {base_feature_cols}")

    results = []
    for crop in core.CROPS:
        feature_cols = build_dataset.feature_cols_for_crop(crop, base_feature_cols, crop_market_cols)
        r = trainer.train_crop(
            df, crop, feature_cols, config["target_template"],
            config.get("model", {}), models_dir, run_id,
        )
        if r:
            results.append(r)
            if r.get("skipped"):
                print(f"  {crop:15s} SKIPPED — {r['skip_reason']}")
            else:
                flag = "✓" if r["cv_r2"] > 0 else "✗"
                print(f"  {flag} {crop:15s} n={r['n_rows']:3d}  R²={r['cv_r2']:6.3f}  "
                      f"RMSE={r['cv_rmse']:8.1f}  features={r['n_features']}")

    training_results = {
        "run_id": run_id, "timestamp": now.isoformat(),
        "config": config, "dataset_meta": meta, "results": results,
    }
    (run_dir / "training_results.json").write_text(json.dumps(training_results, indent=2, default=str))

    results_table.append_new_pipeline_run(
        run_id, now.strftime("%Y-%m-%d"), config, results, run_folder=f"runs/{run_id}"
    )

    print(f"\n✓ Run complete → runs/{run_id}/")
    print("✓ Master log updated → results_log.csv")
    print("  (run `python generate_report.py` whenever you want a presentable writeup)")


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    run(ROOT / arg if arg else CONFIG)
