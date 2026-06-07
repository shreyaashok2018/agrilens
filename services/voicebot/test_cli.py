#!/usr/bin/env python3
"""
AgriLens Voicebot — Interactive CLI Test

Lets you chat with the voicebot directly without a front-end or audio hardware.
Calls the Python modules directly (no server needed).

Usage:
    cd services/voicebot
    python test_cli.py
    python test_cli.py --farmer-id ramu_pilot_001

Requires env vars (put them in a .env file or export manually):
    GCS_BUCKET=agrilens-all
    GCP_PROJECT=agrilens-498715
    GOOGLE_APPLICATION_CREDENTIALS=/path/to/sa-key.json   # local only; not needed on Cloud Run

Commands during the session:
    memory            — show what's stored in this farmer's memory
    profile <crops>   — set crops_sown, e.g.  profile paddy groundnut
    clear             — wipe session history (new conversation, same farmer)
    quit              — exit
"""

import argparse
import os
import sys
import uuid

# Load .env if python-dotenv is available (pip install python-dotenv)
try:
    from dotenv import load_dotenv
    load_dotenv()
    print("[.env loaded]")
except ImportError:
    pass

# Sanity check env vars before importing heavy modules
missing = [v for v in ("GCS_BUCKET", "GCP_PROJECT") if not os.environ.get(v)]
if missing:
    print(f"ERROR: missing env vars: {', '.join(missing)}")
    print("Set them in a .env file or export before running.")
    sys.exit(1)

from farmer_memory import extract_and_store_facts, format_for_prompt, load_context, upsert_profile
from llm import generate_response
from session import store


def print_divider():
    print("─" * 52)


def show_memory(farmer_id: str):
    ctx = load_context(farmer_id)
    p   = ctx["profile"]
    print_divider()
    print("FARMER MEMORY")
    print(f"  Name   : {p.get('name') or '—'}")
    print(f"  Crops  : {', '.join(p.get('crops_sown') or []) or '—'}")
    print(f"  Farm   : {p.get('farm_size_acres') or '—'} acres")
    print(f"  Soil   : {p.get('soil_type') or '—'}")
    snippets = ctx["snippets"]
    print(f"  Snippets stored: {len(snippets)}")
    if snippets:
        print("  Last 10 observations:")
        for s in snippets[-10:]:
            date = s.get("created_at", "")[:10]
            crop = f" [{s['crop']}]" if s.get("crop") else ""
            print(f"    [{date}] [{s['category']}]{crop} {s['text']}")
    print_divider()


def main():
    parser = argparse.ArgumentParser(description="AgriLens Voicebot CLI")
    parser.add_argument("--farmer-id", default="test_farmer_001",
                        help="Farmer ID for memory testing (default: test_farmer_001)")
    args = parser.parse_args()

    farmer_id  = args.farmer_id
    session_id = str(uuid.uuid4())

    print_divider()
    print(" AgriLens Vaani — CLI Test")
    print(f" Farmer  : {farmer_id}")
    print(f" Session : {session_id[:8]}...")
    print(" Commands: memory | profile <crop1> <crop2> | clear | quit")
    print_divider()
    print()

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break

        if not user_input:
            continue

        cmd = user_input.lower()

        if cmd in ("quit", "exit", "q"):
            print("Bye!")
            break

        if cmd == "memory":
            show_memory(farmer_id)
            continue

        if cmd == "clear":
            store.clear(session_id)
            session_id = str(uuid.uuid4())
            print(f"[New session: {session_id[:8]}...]\n")
            continue

        if cmd.startswith("profile "):
            crops = user_input[8:].split()
            upsert_profile(farmer_id, crops_sown=crops)
            print(f"[Profile updated — crops_sown: {crops}]\n")
            continue

        # ── Normal query ──────────────────────────────────────────────────────
        ctx            = load_context(farmer_id)
        farmer_context = format_for_prompt(ctx)

        session  = store.get_or_create(session_id)
        response = generate_response(user_input, session, farmer_context=farmer_context)

        print(f"\nVaani: {response}\n")

        # Extract and store facts inline (background task equivalent for CLI)
        if user_input:
            try:
                extract_and_store_facts(farmer_id, user_input, response)
            except Exception as exc:
                print(f"[fact extraction skipped: {exc}]")


if __name__ == "__main__":
    main()
