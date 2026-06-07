import { useState, useEffect } from "react";
import { getWeather, getAdvisories, getMarket } from "../api";

export default function Dashboard({ district, onNavigate }) {
  const [weather,  setWeather]  = useState(null);
  const [advisory, setAdvisory] = useState(null);
  const [market,   setMarket]   = useState(null);
  const [error,    setError]    = useState(null);

  useEffect(() => {
    Promise.all([
      getWeather(district).then(setWeather),
      getAdvisories(district).then(setAdvisory),
      getMarket(district).then(setMarket),
    ]).catch((e) => setError(e.message));
  }, [district]);

  const activeAdvisoryCount =
    (advisory?.crop_advisories?.length || 0) +
    (advisory?.livestock_advisories?.length || 0);

  const highPriority = [
    ...(advisory?.crop_advisories || []),
    ...(advisory?.livestock_advisories || []),
  ].filter((a) => a.priority === "high").length;

  return (
    <div className="screen">
      <div className="screen-header">
        <div>
          <div className="screen-title">வணக்கம் 👋</div>
          <div className="screen-subtitle">{district} District</div>
        </div>
        <div className="bell">🔔</div>
      </div>

      {error && <div className="error-banner">Could not load data — {error}</div>}

      {/* Weather card */}
      <div className="card card-blue">
        <div className="card-row">
          <span className="card-icon">🌤</span>
          <div>
            <div className="card-label">Weather Summary</div>
            <div className="card-value">
              {weather ? `${weather.temp_c}°C · ${weather.condition}` : "Loading…"}
            </div>
            {weather && (
              <div className="card-sub">Humidity {weather.humidity_pct}% · {weather.forecast_days}-day forecast</div>
            )}
          </div>
        </div>
      </div>

      {/* Active advisories card */}
      <div
        className="card card-amber clickable"
        onClick={() => onNavigate("advisories")}
      >
        <div className="card-row">
          <span className="card-icon">⚠️</span>
          <div style={{ flex: 1 }}>
            <div className="card-label">Active Advisories</div>
            <div className="card-value">
              {advisory ? `${activeAdvisoryCount} Advisories` : "Loading…"}
            </div>
            {highPriority > 0 && (
              <div className="tag tag-red">{highPriority} High Priority</div>
            )}
          </div>
          <span className="chevron">›</span>
        </div>
      </div>

      {/* Market card */}
      <div className="card card-green">
        <div className="card-row">
          <span className="card-icon">📈</span>
          <div>
            <div className="card-label">Market Highlights</div>
            {market ? market.highlights.slice(0, 2).map((h) => (
              <div key={h.crop} className="market-row">
                <span className="market-crop">{h.crop}</span>
                <span className="market-price">₹{h.price_qtl.toLocaleString()}/qtl</span>
                <span className={`market-change ${h.change_pct >= 0 ? "up" : "down"}`}>
                  {h.change_pct >= 0 ? "+" : ""}{h.change_pct}%
                </span>
              </div>
            )) : <div className="card-sub">Loading…</div>}
          </div>
        </div>
      </div>

      {/* Bottom CTA row */}
      <div className="cta-row">
        <button className="cta-btn" onClick={() => onNavigate("crops")}>
          🌾 Crop Recommendation
        </button>
        <button className="cta-btn cta-btn-purple" onClick={() => onNavigate("ask")}>
          🎙 Ask AgriLens
        </button>
      </div>

      {advisory && (
        <div className="bulletin-note">
          Advisory bulletin: {advisory.bulletin_date || "—"} · {advisory.forecast_period || ""}
        </div>
      )}
    </div>
  );
}
