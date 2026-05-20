import React from "react";
import { useState } from "react";

import { DISTRICTS } from "./data/districts";
import { CROP_DATA, DEFAULT_DATA } from "./data/cropData";
import { RISK_CONFIG } from "./data/riskConfig";

function RiskDot({ risk }) {
  return (
    <span
      style={{
        display: "inline-block",
        width: 8,
        height: 8,
        borderRadius: "50%",
        background: RISK_CONFIG[risk].dot,
        marginRight: 6,
      }}
    />
  );
}

function CropCard({ crop, risk, reason }) {
  const cfg = RISK_CONFIG[risk];

  return (
    <div
      style={{
        background: cfg.bg,
        border: `1px solid ${cfg.border}`,
        borderRadius: 12,
        padding: "1rem",
        marginBottom: "1rem",
      }}
    >
      <h3
        style={{
          margin: 0,
          color: cfg.text,
        }}
      >
        {crop}
      </h3>

      <p
        style={{
          marginTop: 8,
          fontWeight: "bold",
          color: cfg.text,
        }}
      >
        <RiskDot risk={risk} />
        {cfg.label}
      </p>

      <p
        style={{
          marginBottom: 0,
          color: "#333",
        }}
      >
        {reason}
      </p>
    </div>
  );
}

export default function App() {
  const [district, setDistrict] = useState("Vellore");

  const recommendations =
    CROP_DATA[district] || DEFAULT_DATA;

  return (
    <div
      style={{
        maxWidth: 700,
        margin: "0 auto",
        padding: "2rem",
      }}
    >
      <h1>AgriLens</h1>

      <p>
        Crop recommendation prototype for Tamil Nadu districts.
      </p>

      <select
        value={district}
        onChange={(e) => setDistrict(e.target.value)}
        style={{
          padding: "0.75rem",
          width: "100%",
          marginBottom: "2rem",
          borderRadius: 8,
          border: "1px solid #ccc",
        }}
      >
        {DISTRICTS.map((d) => (
          <option key={d} value={d}>
            {d}
          </option>
        ))}
      </select>

      {recommendations.map((item, index) => (
        <CropCard
          key={index}
          crop={item.crop}
          risk={item.risk}
          reason={item.reason}
        />
      ))}
    </div>
  );
}