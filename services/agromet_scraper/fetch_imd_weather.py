"""
AgriLens — IMD official weather API fetcher (district warning, rainfall,
nowcast, 7-day city forecast for Vellore).

Runs on the agrilens-fetcher VM (us-central1, static IP registered with IMD —
see the "AgriLens fetcher VM" memory / CONTEXT.md), not Cloud Run: Cloud Run
has no static outbound IP, and IMD's API is IP-registered. Snapshots to GCS:

    gs://{GCS_BUCKET}/processed/imd/vellore_latest.json
    {
      "fetched_at": ...,
      "district": "Vellore",
      "warning":      {...} | null,   # districtwarning, Obj_id 79
      "rainfall":     {...} | null,   # districtrainfall, Obj_id 79
      "nowcast":      {...} | null,   # districtnowcast, Obj_id 79
      "forecast_7day":{...} | null,   # cityforecastloc, Station_Code 43303
    }

The voicebot reads this snapshot (it never calls api.imd.gov.in directly —
same reasoning as fetch_mandi.py and the district bulletin scraper).

Auth: IMD's API needs TWO headers on every data call — a static X-API-KEY
(from the developer portal, doesn't expire) and a short-lived JWT
(Authorization: Bearer ..., 1-hour validity, minted fresh every run via
POST /api/oauth/token.php with the registered account's email+password).
Never cache the JWT — there is no cost to minting a new one per run, and it
removes an entire class of "token expired" bugs.

Env: IMD_API_KEY, IMD_EMAIL, IMD_PASSWORD (required), GCS_BUCKET (default
agrilens-all).
"""

import json
import os
import sys
from datetime import datetime, timezone

import requests
from google.cloud import storage

GCS_BUCKET     = os.environ.get("GCS_BUCKET", "agrilens-all")
SNAPSHOT_BLOB  = "processed/imd/vellore_latest.json"

API_BASE       = "https://api.imd.gov.in/api/v1"
TOKEN_URL      = "https://api.imd.gov.in/api/oauth/token.php"

# Vellore's IMD-internal identifiers — found by fetching the unfiltered
# district/station lists and matching on name (see CONTEXT.md for how).
VELLORE_DISTRICT_ID = 79      # districtwarning / districtrainfall / districtnowcast
VELLORE_STATION_CODE = 43303  # cityforecastloc (7-day forecast)

REQUEST_TIMEOUT = 30


def get_jwt(api_key: str, email: str, password: str) -> str:
    """Mints a fresh JWT (1hr validity) — called once per run, never cached."""
    r = requests.post(
        TOKEN_URL,
        headers={"Content-Type": "application/json"},
        json={"email": email, "password": password},
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    token = r.json().get("access_token", "")
    if not token:
        raise RuntimeError(f"Login succeeded but no access_token in response: {r.text[:200]}")
    return token


def _get_one(endpoint: str, id_param: int, api_key: str, jwt: str) -> dict | None:
    """
    Calls one of the ?id=NNN-filtered endpoints, which return a 1-item list
    for a valid id. Returns None (logged, not raised) on any failure — a
    single endpoint being down shouldn't block the other three.
    """
    try:
        r = requests.get(
            f"{API_BASE}/{endpoint}",
            params={"id": id_param},
            headers={"X-API-KEY": api_key, "Authorization": f"Bearer {jwt}"},
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        if isinstance(data, list) and data:
            return data[0]
        print(f"  {endpoint}: unexpected shape ({type(data).__name__}, "
              f"len={len(data) if hasattr(data, '__len__') else '?'})")
        return None
    except Exception as exc:
        print(f"  {endpoint} failed: {exc}")
        return None


def main() -> None:
    api_key  = os.environ.get("IMD_API_KEY", "")
    email    = os.environ.get("IMD_EMAIL", "")
    password = os.environ.get("IMD_PASSWORD", "")
    if not (api_key and email and password):
        sys.exit("IMD_API_KEY, IMD_EMAIL, and IMD_PASSWORD must all be set")

    try:
        jwt = get_jwt(api_key, email, password)
    except Exception as exc:
        sys.exit(f"IMD login failed — keeping previous snapshot: {exc}")

    warning  = _get_one("districtwarning",  VELLORE_DISTRICT_ID, api_key, jwt)
    rainfall = _get_one("districtrainfall", VELLORE_DISTRICT_ID, api_key, jwt)
    nowcast  = _get_one("districtnowcast",  VELLORE_DISTRICT_ID, api_key, jwt)
    forecast = _get_one("cityforecastloc",  VELLORE_STATION_CODE, api_key, jwt)

    if not any([warning, rainfall, nowcast, forecast]):
        sys.exit("All four IMD endpoints failed — keeping previous snapshot")

    snapshot = {
        "fetched_at":     datetime.now(timezone.utc).isoformat(),
        "district":       "Vellore",
        "warning":        warning,
        "rainfall":       rainfall,
        "nowcast":        nowcast,
        "forecast_7day":  forecast,
    }
    storage.Client().bucket(GCS_BUCKET).blob(SNAPSHOT_BLOB).upload_from_string(
        json.dumps(snapshot, ensure_ascii=False),
        content_type="application/json",
    )
    got = [name for name, v in [("warning", warning), ("rainfall", rainfall),
                                 ("nowcast", nowcast), ("forecast_7day", forecast)] if v]
    print(f"Stored snapshot → gs://{GCS_BUCKET}/{SNAPSHOT_BLOB}  (got: {', '.join(got)})")


if __name__ == "__main__":
    main()
