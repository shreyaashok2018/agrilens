/**
 * AgriLens — API layer
 * All backend and voicebot calls go through here.
 * Set VITE_API_URL and VITE_VOICEBOT_URL in .env for each environment.
 */

const API      = import.meta.env.VITE_API_URL      || "http://localhost:8080";
const VOICEBOT = import.meta.env.VITE_VOICEBOT_URL || "http://localhost:8081";

async function get(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

async function post(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

// ── Backend endpoints ───────────────────────────────────────────────────────

/** Latest advisory JSON from GCS (parsed from TNAU PDF by pdf_pipeline) */
export const getAdvisories = (district = "Vellore") =>
  get(`${API}/advisories?district=${encodeURIComponent(district)}`);

/** Weather summary — stub until IMD API is connected */
export const getWeather = (district = "Vellore") =>
  get(`${API}/weather?district=${encodeURIComponent(district)}`);

/** Market price highlights — stub until Agmarknet is connected */
export const getMarket = (district = "Vellore") =>
  get(`${API}/market?district=${encodeURIComponent(district)}`);

/** Crop risk prediction — ML stub, replace when model is deployed */
export const predict = (payload) => post(`${API}/predict`, payload);

// ── Voicebot endpoints ──────────────────────────────────────────────────────

/**
 * Text query to the voicebot (no audio required).
 * Returns { response: string (Tamil), session_id: string }
 */
export const textQuery = (query, sessionId = "", farmerId = "") =>
  post(`${VOICEBOT}/text`, { query, session_id: sessionId, farmer_id: farmerId });

/** Speak Tamil text — returns MP3 blob URL ready to play */
export async function speakText(text) {
  const res = await fetch(`${VOICEBOT}/tts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) throw new Error(`TTS ${res.status}`);
  const bytes = await res.arrayBuffer();
  return URL.createObjectURL(new Blob([bytes], { type: "audio/mpeg" }));
}
