import { useState } from "react";
import { predict } from "../api";
import { DISTRICTS } from "../data/districts";

function currentWeek() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() + 3 - ((d.getDay() + 6) % 7));
  const w1 = new Date(d.getFullYear(), 0, 4);
  return 1 + Math.round(((d - w1) / 86400000 - 3 + ((w1.getDay() + 6) % 7)) / 7);
}

const RISK_STYLE = {
  low:    { bg: "#EAF3DE", border: "#97C459", text: "#27500A", dot: "#639922" },
  medium: { bg: "#FAEEDA", border: "#EF9F27", text: "#633806", dot: "#BA7517" },
  high:   { bg: "#FCEBEB", border: "#F09595", text: "#791F1F", dot: "#E24B4A" },
};

function CropCard({ rec, rank }) {
  const s = RISK_STYLE[rec.risk] || RISK_STYLE.medium;
  return (
    <div className="crop-rec-card" style={{ borderLeftColor: s.dot }}>
      <div className="crop-rec-rank" style={{ color: s.dot }}>#{rank}</div>
      <div style={{ flex: 1 }}>
        <div className="crop-rec-name">{rec.crop}</div>
        <span className="risk-tag" style={{ background: s.bg, color: s.text, border: `1px solid ${s.border}` }}>
          <span style={{ background: s.dot, width: 6, height: 6, borderRadius: "50%", display: "inline-block", marginRight: 5 }} />
          {rec.risk === "low" ? "Low Risk" : rec.risk === "medium" ? "Medium Risk" : "High Risk"}
        </span>
        <div className="crop-rec-reasons">
          {rec.reasons.map((r, i) => <span key={i} className="reason-tag">{r}</span>)}
        </div>
      </div>
      <div className="crop-rec-score">
        <div className="score-num">{rec.opportunity_score.toFixed(0)}</div>
        <div className="score-label">/ 100</div>
        <div className="score-bar">
          <div className="score-fill" style={{ width: `${rec.opportunity_score}%`, background: s.dot }} />
        </div>
      </div>
    </div>
  );
}

export default function CropRec({ district: defaultDistrict }) {
  const [district, setDistrict] = useState(defaultDistrict);
  const [results,  setResults]  = useState(null);
  const [loading,  setLoading]  = useState(false);
  const [error,    setError]    = useState(null);

  async function handleRun() {
    setLoading(true);
    setError(null);
    try {
      const data = await predict({
        district,
        week:    currentWeek(),
        year:    new Date().getFullYear(),
        weather: { rainfall_mm: 45, temp_avg: 28, humidity: 72 },
        market:  { market_price: 2200, price_change_pct: 5, volatility: 0.12 },
      });
      setResults(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="screen">
      <div className="screen-header">
        <div>
          <div className="screen-title">Crop Recommendation</div>
          <div className="screen-subtitle">ML-powered risk ranking</div>
        </div>
      </div>

      <div className="card">
        <label className="field-label">District</label>
        <select
          className="field-select"
          value={district}
          onChange={(e) => { setDistrict(e.target.value); setResults(null); }}
        >
          {DISTRICTS.map((d) => <option key={d}>{d}</option>)}
        </select>

        <div className="stub-note">
          ⚙️ Weather &amp; market inputs use default values. Connect live data sources to personalise.
        </div>

        <button className="btn-primary" onClick={handleRun} disabled={loading}>
          {loading ? "Analysing…" : "Get Recommendations →"}
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {results && (
        <>
          <div className="section-label">
            Results for {results.district} · Week {results.week}
          </div>
          {results.recommendations.map((rec, i) => (
            <CropCard key={rec.crop} rec={rec} rank={i + 1} />
          ))}
        </>
      )}
    </div>
  );
}
