"""
AgriLens — Presentable report generator (run by hand, whenever you want one)
==============================================================================
This is NOT run automatically by run_experiment.py — it only ever touches
results_log.csv. This script is something YOU run manually when you
want a clean, presentation-ready writeup to attach to an email or show someone.

What it does:
  1. Reads the entire results_log.csv (every run, every crop, full history).
  2. Sends it to Gemini with the project context and asks it to write a
     well-formatted report — using its own judgment to skip duplicate/near-
     identical runs and to not present obviously bad results as if they were
     good. We deliberately do NOT hand it a rigid template; we trust it to
     produce something well-organised and honest.
  3. Converts Gemini's Markdown straight to PDF (via pandoc + pdflatex) and
     saves reports/report_<timestamp>.pdf — ready to attach to an email.
     The intermediate .md is kept alongside it in case you want to edit text
     before re-rendering.

Setup:
  Needs GEMINI_API_KEY in your environment (or in ml/.env — see .env.example).
  You already have one in services/voicebot/.env — easiest is to copy that
  same value into ml/.env.
  Needs `pandoc` + a LaTeX engine (`pdflatex` or `xelatex`) on PATH for the
  PDF step. If neither is found, the .md is still saved and you'll get a
  clear message instead of a PDF.

Usage:
    cd ml/
    python generate_report.py
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT         = Path(__file__).parent
RESULTS_CSV  = ROOT / "results_log.csv"
REPORTS_DIR  = ROOT / "reports"


def _load_env_file(path: Path) -> None:
    """Tiny .env parser (no external dependency) — only sets vars not already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _get_client_and_model():
    # Look for GEMINI_API_KEY in: real environment, ml/.env, then the existing
    # services/voicebot/.env (so you don't have to copy the key around).
    _load_env_file(ROOT / ".env")
    _load_env_file(ROOT.parent / "services" / "voicebot" / ".env")

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("✗ GEMINI_API_KEY not set. Add it to ml/.env (see ml/.env.example),")
        print("  or export it in your shell. You already have one in")
        print("  services/voicebot/.env — easiest is to copy that line into ml/.env.")
        sys.exit(1)

    try:
        from google import genai
    except ImportError:
        print("✗ google-genai not installed. Run: pip install google-genai")
        sys.exit(1)

    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    return genai.Client(api_key=api_key), model


PROMPT_TEMPLATE = """\
You are helping a researcher (Shreya) prepare a presentable summary of her
machine learning experiments for AgriLens, an agricultural advisory project
predicting crop yield (kg/ha) for farmers in Vellore district, Tamil Nadu,
India, from climate and market-price data. This is for a research
publication and farmer pilot — the audience for this report is academic
advisors / professors and project collaborators, by email or in a meeting.

Below is the COMPLETE history of every experiment run so far, as raw CSV.
Each row is one (training run x crop) result. Columns include: when it ran,
which pipeline/config produced it, the model type and its settings, the data
settings used (which features/dataset), how many rows/features were used,
cross-validated R² / RMSE / MAE, the mean and spread of the actual yield
label, where the model file and full run folder live, and a free-text notes
field. Some rows include a full JSON dump of the exact config used
(config_json column) if you need any other detail not broken out into its
own column.

Use your own judgment to turn this into a well-organised, honest, readable
report. Some guidance, but you should use your judgment beyond this:
  - If there are many near-duplicate or repeated runs of basically the same
    experiment, don't list every single one — summarise or pick the most
    representative/most recent and say so, rather than padding the report.
  - Don't present a clearly bad result (e.g. strongly negative R², extremely
    small sample size, runs that look like test/debug runs rather than real
    experiments) as if it were a highlight. You can still mention real
    limitations honestly — just don't make a weak run look like a result
    worth presenting on its own. If something is junk/test data rather than
    a real experiment, leave it out rather than dignifying it with a table row.
  - Explain briefly, in plain language, what's being predicted and why
    (e.g. presow-only features = usable at sowing time, not retrospective)
    so a reader unfamiliar with the project's internal jargon can follow it.
  - Be honest about limitations (small sample sizes, negative R² for some
    crops, etc.) — this is for a researcher's own use, overselling it would
    backfire with her advisors.
  - Use clear headers, short explanatory prose, and tables where useful.
    Output should be clean Markdown, ready to paste into an email or doc.

Here is the full results log (CSV):

```
{csv_data}
```

Write the report now.
"""


def _markdown_to_pdf(md_path: Path) -> Path | None:
    """Convert a .md file to a same-named .pdf via pandoc, return the PDF path
    on success, or None (with an explanation printed) if the toolchain isn't
    available — caller still has the .md either way."""
    if shutil.which("pandoc") is None:
        print("⚠  pandoc not found — keeping the Markdown only (no PDF).")
        print("   Install pandoc + a LaTeX engine to enable PDF output.")
        return None

    engine = "pdflatex" if shutil.which("pdflatex") else (
        "xelatex" if shutil.which("xelatex") else None
    )
    if engine is None:
        print("⚠  No LaTeX engine (pdflatex/xelatex) found — keeping the Markdown only.")
        return None

    pdf_path = md_path.with_suffix(".pdf")
    result = subprocess.run(
        [
            "pandoc", str(md_path), "-o", str(pdf_path),
            f"--pdf-engine={engine}",
            "-V", "geometry:margin=1in",
        ],
        capture_output=True, text=True,
    )
    if result.returncode != 0 or not pdf_path.exists():
        print("⚠  pandoc failed to produce a PDF — keeping the Markdown only.")
        print(result.stderr[-2000:])
        return None
    return pdf_path


def main():
    if not RESULTS_CSV.exists() or RESULTS_CSV.stat().st_size == 0:
        print(f"✗ {RESULTS_CSV} doesn't exist yet — run an experiment first.")
        sys.exit(1)

    csv_data = RESULTS_CSV.read_text()
    if csv_data.count("\n") <= 1:
        print("✗ results_log.csv has a header but no rows yet — run an experiment first.")
        sys.exit(1)

    client, model = _get_client_and_model()
    prompt = PROMPT_TEMPLATE.format(csv_data=csv_data)

    print(f"Sending {csv_data.count(chr(10))} rows to {model}...")
    response = client.models.generate_content(model=model, contents=prompt)
    report_text = response.text

    REPORTS_DIR.mkdir(exist_ok=True)
    now = dt.datetime.now()
    md_path = REPORTS_DIR / f"report_{now:%Y%m%d_%H%M%S}.md"
    md_path.write_text(report_text)
    print(f"✓ Markdown saved → {md_path.relative_to(ROOT)}")

    pdf_path = _markdown_to_pdf(md_path)
    if pdf_path:
        print(f"✓ PDF saved      → {pdf_path.relative_to(ROOT)}")
    else:
        print(f"  (no PDF this time — see warning above; {md_path.name} is still there to read/convert by hand)")


if __name__ == "__main__":
    main()
