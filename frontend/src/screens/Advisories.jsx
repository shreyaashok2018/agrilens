import { useState, useEffect } from "react";
import { getAdvisories } from "../api";

const CATEGORY_ICON = {
  pest:        "🐛",
  disease:     "🦠",
  irrigation:  "💧",
  fertilizer:  "🌿",
  harvest:     "🌾",
  planting:    "🌱",
  heat_stress: "🌡",
  nutrition:   "🥦",
  management:  "📋",
  hygiene:     "🧹",
  poisoning:   "⚠️",
  general:     "📌",
  weather:     "🌦",
};

function AdvisoryCard({ item, type }) {
  const [expanded, setExpanded] = useState(false);
  const icon = CATEGORY_ICON[item.category] || "📌";
  const name = type === "crop"
    ? `${item.crop} ${item.crop_ta ? `· ${item.crop_ta}` : ""}`
    : `${item.animal} ${item.animal_ta ? `· ${item.animal_ta}` : ""}`;

  return (
    <div
      className={`advisory-card priority-${item.priority}`}
      onClick={() => setExpanded((e) => !e)}
    >
      <div className="advisory-header">
        <span className="advisory-icon">{icon}</span>
        <div style={{ flex: 1 }}>
          <div className="advisory-name">{name}</div>
          {item.stage && <div className="advisory-stage">Stage: {item.stage}</div>}
        </div>
        <span className={`priority-badge priority-${item.priority}`}>
          {item.priority}
        </span>
        <span className="advisory-chevron">{expanded ? "▾" : "›"}</span>
      </div>

      <div className="advisory-action">{item.action_ta || item.action}</div>

      {expanded && (
        <div className="advisory-detail">
          <div className="advisory-row">
            <span className="advisory-label">English:</span> {item.action}
          </div>
          {item.reason_ta && (
            <div className="advisory-row">
              <span className="advisory-label">காரணம்:</span> {item.reason_ta}
            </div>
          )}
          {item.reason && (
            <div className="advisory-row">
              <span className="advisory-label">Reason:</span> {item.reason}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function Advisories({ district }) {
  const [data,    setData]    = useState(null);
  const [error,   setError]   = useState(null);
  const [tab,     setTab]     = useState("crop"); // "crop" | "livestock"

  useEffect(() => {
    getAdvisories(district)
      .then(setData)
      .catch((e) => setError(e.message));
  }, [district]);

  if (error) return <div className="screen"><div className="error-banner">{error}</div></div>;
  if (!data)  return <div className="screen"><div className="loading">Loading advisories…</div></div>;

  const cropItems      = data.crop_advisories      || [];
  const livestockItems = data.livestock_advisories || [];

  return (
    <div className="screen">
      <div className="screen-header">
        <div>
          <div className="screen-title">Advisories</div>
          <div className="screen-subtitle">
            {data.bulletin_date} · {data.forecast_period}
          </div>
        </div>
      </div>

      {/* Tab switcher */}
      <div className="tab-row">
        <button
          className={`tab-btn ${tab === "crop" ? "active" : ""}`}
          onClick={() => setTab("crop")}
        >
          🌾 Crops ({cropItems.length})
        </button>
        <button
          className={`tab-btn ${tab === "livestock" ? "active" : ""}`}
          onClick={() => setTab("livestock")}
        >
          🐄 Livestock ({livestockItems.length})
        </button>
      </div>

      {/* High priority banner */}
      {tab === "crop" && cropItems.filter((c) => c.priority === "high").length > 0 && (
        <div className="priority-banner">
          ⚠️ {cropItems.filter((c) => c.priority === "high").length} high-priority crop alerts
        </div>
      )}

      {/* Cards */}
      <div className="advisory-list">
        {(tab === "crop" ? cropItems : livestockItems).map((item, i) => (
          <AdvisoryCard key={i} item={item} type={tab} />
        ))}
        {(tab === "crop" ? cropItems : livestockItems).length === 0 && (
          <div className="empty-state">No {tab} advisories in this bulletin.</div>
        )}
      </div>
    </div>
  );
}
