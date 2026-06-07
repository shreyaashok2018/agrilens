import { useState } from "react";
import "./App.css";

// ── Constants ────────────────────────────────────────────────────────────
const DISTRICTS = [
  "Chennai","Coimbatore","Cuddalore","Dharmapuri","Dindigul","Erode",
  "Kancheepuram","Kanyakumari","Karur","Krishnagiri","Madurai",
  "Nagapattinam","Namakkal","Nilgiris","Perambalur","Pudukkottai",
  "Ramanathapuram","Salem","Sivaganga","Thanjavur","Theni","Thoothukudi",
  "Tiruchirappalli","Tirunelveli","Tiruppur","Tiruvallur","Tiruvannamalai",
  "Tiruvarur","Vellore","Villupuram","Virudhunagar"
];

const SOIL_TYPES = ["loam","red loam","sandy loam","clay loam","black cotton"];

// ── Replace with your actual Cloud Run URL ───────────────────────────────
const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8080";

// ── Helper: current ISO week ─────────────────────────────────────────────
function currentWeek() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() + 3 - ((d.getDay() + 6) % 7));
  const week1 = new Date(d.getFullYear(), 0, 4);
  return 1 + Math.round(((d - week1) / 86400000 - 3 + ((week1.getDay() + 6) % 7)) / 7);
}

// ── CropCard ─────────────────────────────────────────────────────────────
function CropCard({ rec, rank, style }) {
  return (
    <div className={`crop-card risk-${rec.risk}`} style={style}>
      <div className="crop-rank">{rank}</div>
      <div className="crop-info">
        <div className="crop-name">{rec.crop}</div>
        <span className={`risk-badge ${rec.risk}`}>
          <span className="risk-badge-dot" />
          {rec.risk === "low" ? "Low Risk" : rec.risk === "medium" ? "Medium Risk" : "High Risk"}
        </span>
        <div className="crop-reasons">
          {rec.reasons.map((r, i) => (
            <span key={i} className="crop-reason-tag">{r}</span>
          ))}
        </div>
      </div>
      <div className="crop-score-block">
        <div className="crop-score">{rec.opportunity_score.toFixed(0)}</div>
        <div className="crop-score-label">Score / 100</div>
        <div className="score-bar-wrap">
          <div
            className="score-bar-fill"
            style={{ width: `${rec.opportunity_score}%` }}
          />
        </div>
      </div>
    </div>
  );
}

// ── FormField ─────────────────────────────────────────────────────────────
function Field({ label, hint, children }) {
  return (
    <div className="form-group">
      <label className="form-label">{label}</label>
      {children}
      {hint && <span className="form-hint">{hint}</span>}
    </div>
  );
}

// ── App ───────────────────────────────────────────────────────────────────
export default function App() {
  const year = new Date().getFullYear();
  const week = currentWeek();

  const [form, setForm] = useState({
    district: "Vellore",
    soil_type: "loam",
    pH: "6.5",
    advisory_risk: "3",
    pest_risk: "3",
    yield_proxy: "5",
    rainfall_mm: "45",
    temp_avg: "28",
    humidity: "72",
    market_price: "2200",
    price_change_pct: "5",
    volatility: "0.12",
  });

  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);

  function set(key) {
    return (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setResults(null);

    const payload = {
      district: form.district,
      week,
      year,
      weather: {
        rainfall_mm: parseFloat(form.rainfall_mm),
        temp_avg: parseFloat(form.temp_avg),
        humidity: parseFloat(form.humidity),
      },
      market: {
        market_price: parseFloat(form.market_price),
        price_change_pct: parseFloat(form.price_change_pct),
        volatility: parseFloat(form.volatility),
      },
      soil_type: form.soil_type,
      pH: parseFloat(form.pH),
      advisory_risk: parseFloat(form.advisory_risk),
      pest_risk: parseFloat(form.pest_risk),
      yield_proxy: parseFloat(form.yield_proxy),
    };

    try {
      const res = await fetch(`${API_BASE}/predict`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Server error ${res.status}`);
      }
      setResults(await res.json());
    } catch (err) {
      setError(err.message || "Could not reach the server. Is the backend running?");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app">
      {/* Header */}
      <header className="header">
        <div className="header-logo">
          <div className="header-logo-icon">🌾</div>
          <span className="header-wordmark">AgriLens</span>
        </div>
        <span className="header-tag">Tamil Nadu · Crop Intelligence</span>
      </header>

      {/* Hero */}
      <section className="hero">
        <div className="hero-eyebrow">
          <span className="hero-eyebrow-dot" />
          ML-powered recommendations
        </div>
        <h1>Smart crop choices for <em>Tamil Nadu</em> farmers</h1>
        <p className="hero-sub">
          Enter your district's current conditions — weather, soil, and market — 
          to get ranked crop recommendations with risk analysis.
        </p>
      </section>

      {/* Main */}
      <main className="main">
        <form onSubmit={handleSubmit}>
          <div className="form-card">
            <div className="form-card-title">
              <div className="form-card-title-icon">📍</div>
              District &amp; Soil
            </div>

            <div className="form-district">
              <label className="form-label" style={{ marginBottom: 4, display: "block" }}>District</label>
              <select className="form-select" value={form.district} onChange={set("district")}>
                {DISTRICTS.map((d) => <option key={d}>{d}</option>)}
              </select>
            </div>

            <div className="form-grid">
              <Field label="Soil Type">
                <select className="form-select" value={form.soil_type} onChange={set("soil_type")}>
                  {SOIL_TYPES.map((s) => <option key={s}>{s}</option>)}
                </select>
              </Field>
              <Field label="Soil pH" hint="Typically 6.0 – 7.5">
                <input className="form-input" type="number" step="0.1" min="3" max="10"
                  value={form.pH} onChange={set("pH")} />
              </Field>
              <Field label="Yield Proxy" hint="District baseline 0–10">
                <input className="form-input" type="number" step="0.5" min="0" max="10"
                  value={form.yield_proxy} onChange={set("yield_proxy")} />
              </Field>
            </div>

            <div className="form-section-label">🌦 Weather Conditions</div>
            <div className="form-grid">
              <Field label="Rainfall (mm)" hint="Current / forecast">
                <input className="form-input" type="number" step="0.1" min="0" max="500"
                  value={form.rainfall_mm} onChange={set("rainfall_mm")} />
              </Field>
              <Field label="Avg Temperature (°C)">
                <input className="form-input" type="number" step="0.5" min="0" max="50"
                  value={form.temp_avg} onChange={set("temp_avg")} />
              </Field>
              <Field label="Humidity (%)">
                <input className="form-input" type="number" step="1" min="0" max="100"
                  value={form.humidity} onChange={set("humidity")} />
              </Field>
            </div>

            <div className="form-section-label">📈 Market Conditions</div>
            <div className="form-grid">
              <Field label="Market Price (₹/quintal)">
                <input className="form-input" type="number" step="10" min="0"
                  value={form.market_price} onChange={set("market_price")} />
              </Field>
              <Field label="Price Change (%)" hint="vs seasonal avg">
                <input className="form-input" type="number" step="0.1" min="-100" max="100"
                  value={form.price_change_pct} onChange={set("price_change_pct")} />
              </Field>
              <Field label="Volatility (0–1)" hint="Price instability index">
                <input className="form-input" type="number" step="0.01" min="0" max="1"
                  value={form.volatility} onChange={set("volatility")} />
              </Field>
            </div>

            <div className="form-section-label">⚠️ Risk Indicators</div>
            <div className="form-grid">
              <Field label="Advisory Risk (0–10)" hint="Govt / extension index">
                <input className="form-input" type="number" step="0.5" min="0" max="10"
                  value={form.advisory_risk} onChange={set("advisory_risk")} />
              </Field>
              <Field label="Pest Risk (0–10)">
                <input className="form-input" type="number" step="0.5" min="0" max="10"
                  value={form.pest_risk} onChange={set("pest_risk")} />
              </Field>
            </div>

            <button className="btn-submit" type="submit" disabled={loading}>
              {loading
                ? <><span className="spinner" /> Analysing…</>
                : "→  Get Crop Recommendations"
              }
            </button>
          </div>
        </form>

        {/* Error */}
        {error && (
          <div className="error-box">⚠ {error}</div>
        )}

        {/* Results */}
        {results && (
          <section>
            <div className="results-header">
              <h2 className="results-title">Recommendations for {results.district}</h2>
              <span className="results-meta">Week {results.week} · {results.year}</span>
            </div>
            <div className="results-grid">
              {results.recommendations.map((rec, i) => (
                <CropCard
                  key={rec.crop}
                  rec={rec}
                  rank={i + 1}
                  style={{ animationDelay: `${i * 60}ms` }}
                />
              ))}
            </div>
          </section>
        )}
      </main>

      <footer className="footer">
        AgriLens · Crop intelligence for Tamil Nadu ·{" "}
        Data sourced from IMD agromet bulletins &amp; market reports
      </footer>
    </div>
  );
}
