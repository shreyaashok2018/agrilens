"""
Fetch historical climate data for Vellore from NASA POWER.
Free API, no key needed. Covers 1981–present.

Run ONCE:
    cd ml/
    python fetch_climate_historical.py

Saves: data/climate_historical_vellore.csv
Columns: year, month, temp_c, precip_mm, humidity_pct
"""

import json
import time
from pathlib import Path

import requests
import pandas as pd

# Vellore district centroid
LAT  = 12.9165
LON  = 79.1325
START = 1990
END   = 2017

OUT = Path(__file__).parent / "data" / "climate_historical_vellore.csv"

URL = (
    "https://power.larc.nasa.gov/api/temporal/monthly/point"
    f"?parameters=T2M,PRECTOTCORR,RH2M"
    f"&community=AG"
    f"&longitude={LON}&latitude={LAT}"
    f"&start={START}&end={END}"
    f"&format=JSON"
)

print(f"Fetching NASA POWER data for Vellore ({LAT}°N, {LON}°E), {START}–{END}...")
r = requests.get(URL, timeout=60)
r.raise_for_status()

data   = r.json()
params = data["properties"]["parameter"]

t2m   = params["T2M"]          # °C monthly mean temp
precip = params["PRECTOTCORR"] # mm/day monthly mean precip → ×days = monthly total
rh2m  = params["RH2M"]         # % relative humidity

# Build rows: key format is "YYYYMM"
rows = []
import calendar
for key in sorted(t2m.keys()):
    year  = int(key[:4])
    month = int(key[4:])
    if month == 13:           # NASA uses 13 for annual mean — skip
        continue
    days  = calendar.monthrange(year, month)[1]
    rows.append({
        "year":         year,
        "month":        month,
        "temp_c":       round(t2m[key], 3),
        "precip_mm":    round(precip[key] * days, 2),   # mm/day × days
        "humidity_pct": round(rh2m[key], 2),
    })

df = pd.DataFrame(rows)
df.to_csv(OUT, index=False)
print(f"Saved {len(df)} rows → {OUT}")
print(df.head(6).to_string(index=False))
