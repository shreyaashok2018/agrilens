"""
AgriLens Voicebot — In-memory session store.

Why in-memory (not Redis)?
  - Sessions are short: 5-10 exchanges, ~30 min max.
  - History overhead is tiny: ~300 extra tokens per exchange at Gemini Flash
    pricing works out to ~$0.00002 — effectively free.
  - No external dependency, nothing to provision.
  - Tradeoff: if Cloud Run scales to zero and restarts mid-session, history
    is lost. Farmers would need to re-state context — acceptable given how
    short sessions are. Upgrade to Redis/Firestore if this becomes a problem.

History format per session:
  [{"role": "user",  "parts": [{"text": "..."}]},
   {"role": "model", "parts": [{"text": "..."}]}, ...]

Only clean text turns are stored (tool-call rounds are ephemeral per LLM call).
"""

import logging
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger("voicebot.session")

SESSION_TTL_SECONDS  = 1800   # 30 minutes idle before expiry
MAX_HISTORY_TURNS    = 6      # keep last 6 complete turns (12 entries) to bound tokens
CLEANUP_INTERVAL_SEC = 600    # background cleanup every 10 min


@dataclass
class Session:
    session_id:  str
    history:     list = field(default_factory=list)   # list of {"role":..,"parts":..} dicts
    last_active: float = field(default_factory=time.monotonic)
    # Technical stats from the most recent generate_response call on this
    # session (tool rounds, tokens, …) — read by main.py for metrics logging.
    last_stats:  dict = field(default_factory=dict)


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        # Daemon thread cleans up stale sessions silently
        t = threading.Thread(target=self._cleanup_loop, daemon=True)
        t.start()

    def get_or_create(self, session_id: str) -> Session:
        with self._lock:
            if session_id not in self._sessions:
                log.info("New session: %s", session_id)
                self._sessions[session_id] = Session(session_id=session_id)
            s = self._sessions[session_id]
            s.last_active = time.monotonic()
            return s

    def save(self, session: Session) -> None:
        """Persist a session after a turn completes. Trims history to cap tokens."""
        with self._lock:
            # Each "turn" = 1 user entry + 1 model entry = 2 items
            max_items = MAX_HISTORY_TURNS * 2
            if len(session.history) > max_items:
                session.history = session.history[-max_items:]
            session.last_active = time.monotonic()
            self._sessions[session.session_id] = session

    def clear(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)
            log.info("Session cleared: %s", session_id)

    # ── Background cleanup ────────────────────────────────────────────────────

    def _cleanup_loop(self) -> None:
        while True:
            time.sleep(CLEANUP_INTERVAL_SEC)
            self._cleanup()

    def _cleanup(self) -> None:
        cutoff = time.monotonic() - SESSION_TTL_SECONDS
        with self._lock:
            expired = [sid for sid, s in self._sessions.items() if s.last_active < cutoff]
            for sid in expired:
                del self._sessions[sid]
            if expired:
                log.info("Cleaned up %d expired session(s)", len(expired))


# ── Module-level singleton used by main.py and llm.py ────────────────────────
store = SessionStore()
