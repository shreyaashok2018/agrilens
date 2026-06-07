import { DISTRICTS } from "../data/districts";

export default function Profile({ district, onDistrictChange }) {
  return (
    <div className="screen">
      <div className="screen-header">
        <div className="screen-title">Profile</div>
      </div>

      <div className="card">
        <div className="profile-section-label">My Farm Details</div>

        <label className="field-label">District</label>
        <select
          className="field-select"
          value={district}
          onChange={(e) => onDistrictChange(e.target.value)}
        >
          {DISTRICTS.map((d) => <option key={d}>{d}</option>)}
        </select>

        <div className="profile-placeholder-row">
          <span>Farm Size</span><span className="muted">— Add in app</span>
        </div>
        <div className="profile-placeholder-row">
          <span>Soil Type</span><span className="muted">— Add in app</span>
        </div>
        <div className="profile-placeholder-row">
          <span>Primary Crop</span><span className="muted">— Add in app</span>
        </div>
      </div>

      <div className="card">
        <div className="profile-section-label">Preferences</div>
        <div className="profile-placeholder-row">
          <span>Preferred Crops</span><span className="muted">— Coming soon</span>
        </div>
        <div className="profile-placeholder-row">
          <span>Language</span><span className="muted">தமிழ் / English</span>
        </div>
        <div className="profile-placeholder-row">
          <span>Notifications</span><span className="muted">— Coming soon</span>
        </div>
      </div>

      <div className="card">
        <div className="profile-section-label">Saved Predictions</div>
        <div className="empty-state">No saved predictions yet.</div>
      </div>

      <div className="stub-note" style={{ margin: "1rem 0" }}>
        Full profile management connects to Firebase Auth in the next phase.
      </div>
    </div>
  );
}
