import { useState } from "react";
import Dashboard  from "./screens/Dashboard";
import Advisories from "./screens/Advisories";
import CropRec    from "./screens/CropRec";
import Ask        from "./screens/Ask";
import Profile    from "./screens/Profile";

const TABS = [
  { id: "home",       label: "Home",       icon: "🏠" },
  { id: "crops",      label: "Crops",      icon: "🌾" },
  { id: "ask",        label: "Ask",        icon: "🎙" },
  { id: "advisories", label: "Advisories", icon: "📋" },
  { id: "profile",    label: "Profile",    icon: "👤" },
];

export default function App() {
  const [tab,      setTab]      = useState("home");
  const [district, setDistrict] = useState("Vellore");

  function renderScreen() {
    switch (tab) {
      case "home":       return <Dashboard  district={district} onNavigate={setTab} />;
      case "crops":      return <CropRec    district={district} />;
      case "ask":        return <Ask        farmerId="" />;
      case "advisories": return <Advisories district={district} />;
      case "profile":    return <Profile    district={district} onDistrictChange={setDistrict} />;
      default:           return null;
    }
  }

  return (
    <div className="app-shell">
      <div className="app-content">
        {renderScreen()}
      </div>

      <nav className="bottom-nav">
        {TABS.map((t) => (
          <button
            key={t.id}
            className={`nav-tab ${tab === t.id ? "active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            <span className="nav-icon">{t.icon}</span>
            <span className="nav-label">{t.label}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
