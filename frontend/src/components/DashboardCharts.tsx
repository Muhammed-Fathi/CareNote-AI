import type { Patient } from '../services/api';
import type { DocumentMeta, Task } from '../services/workflow';

export function DashboardCharts({
  patients,
  docsByPatientId,
  docCountsStatus,
  tasks,
  tasksStatus,
  onSelectPatient,
}: {
  patients: Patient[];
  docsByPatientId: Record<string, DocumentMeta[]>;
  docCountsStatus: 'loading' | 'ready' | 'unavailable';
  tasks: Task[];
  tasksStatus: 'loading' | 'ready' | 'unavailable';
  onSelectPatient: (patient: Patient) => void;
}) {
  const maxObs = Math.max(1, ...patients.map((p) => p.observation_count));

  const allDocs = Object.values(docsByPatientId).flat();
  const verifiedDocs = allDocs.filter((d) => d.extraction_status === 'verified').length;
  const pendingDocs = allDocs.filter(
    (d) =>
      d.extraction_status === 'needs_verification' ||
      d.extraction_status === 'extracted' ||
      d.extraction_status === 'pending',
  ).length;
  const failedDocs = Math.max(0, allDocs.length - verifiedDocs - pendingDocs);

  const openTasks = tasks.filter((t) => t.status === 'open').length;
  const completedTasks = tasks.filter((t) => t.status === 'completed').length;

  // SVG Donut math (radius = 44, circumference = 2 * pi * 44 ≈ 276.46)
  const r = 44;
  const circ = 2 * Math.PI * r;
  const totalDocs = allDocs.length;
  const verifiedLen = totalDocs > 0 ? (verifiedDocs / totalDocs) * circ : 0;
  const pendingLen = totalDocs > 0 ? (pendingDocs / totalDocs) * circ : 0;
  const failedLen = totalDocs > 0 ? (failedDocs / totalDocs) * circ : 0;

  return (
    <div className="dashboard-charts-row" aria-label="Workspace data overview charts">
      <div className="card chart-overview-card">
        <div className="card-title">
          <div>
            <div className="eyebrow">RECORD DISTRIBUTION</div>
            <h3>Observations by patient</h3>
            <p>Proportional count of recorded measurements across loaded patients.</p>
          </div>
          <span className="status status--neutral">
            {patients.reduce((acc, p) => acc + p.observation_count, 0)} total
          </span>
        </div>

        {patients.length === 0 ? (
          <div className="empty-inline">
            <p>No assigned patients loaded</p>
            <small>Assigned patient observation bars appear here once records are loaded.</small>
          </div>
        ) : (
          <div className="hbar-list">
            {patients.slice(0, 6).map((p) => {
              const pct = Math.max(6, Math.round((p.observation_count / maxObs) * 100));
              return (
                <button
                  type="button"
                  key={p.id}
                  className="hbar-row"
                  onClick={() => onSelectPatient(p)}
                >
                  <div className="hbar-label">
                    <strong>{p.external_ref}</strong>
                    <span>{p.observation_count} obs</span>
                  </div>
                  <div className="hbar-track" aria-hidden="true">
                    <div
                      className="hbar-fill"
                      style={{ width: `${p.observation_count === 0 ? 0 : pct}%` }}
                    />
                  </div>
                  <span className="hbar-value">{p.observation_count}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      <div className="card chart-overview-card">
        <div className="card-title">
          <div>
            <div className="eyebrow">VERIFICATION &amp; TASKS</div>
            <h3>Document &amp; follow-up status</h3>
            <p>Live breakdown from loaded laboratory reports and follow-up tasks.</p>
          </div>
          <span
            className={`status ${
              pendingDocs > 0 ? 'status--warn' : totalDocs > 0 ? 'status--ok' : 'status--neutral'
            }`}
          >
            {docCountsStatus === 'ready'
              ? `${verifiedDocs}/${totalDocs} verified`
              : docCountsStatus}
          </span>
        </div>

        {docCountsStatus === 'loading' ? (
          <div className="empty-inline">
            <p>Loading verification breakdown…</p>
          </div>
        ) : docCountsStatus === 'unavailable' ? (
          <div className="empty-inline">
            <p>Document status chart unavailable</p>
            <small>Document verification metrics require the workflow documents endpoint.</small>
          </div>
        ) : (
          <div className="donut-layout">
            <div className="donut-wrap">
              <svg viewBox="0 0 120 120" className="donut-svg" role="img" aria-label="Document verification status donut chart">
                <circle
                  cx="60"
                  cy="60"
                  r={r}
                  fill="none"
                  stroke="#E2E8F0"
                  strokeWidth="13"
                />
                {totalDocs > 0 && verifiedLen > 0 && (
                  <circle
                    cx="60"
                    cy="60"
                    r={r}
                    fill="none"
                    stroke="#0F766E"
                    strokeWidth="13"
                    strokeDasharray={`${verifiedLen} ${circ}`}
                    strokeDashoffset={0}
                    transform="rotate(-90 60 60)"
                  />
                )}
                {totalDocs > 0 && pendingLen > 0 && (
                  <circle
                    cx="60"
                    cy="60"
                    r={r}
                    fill="none"
                    stroke="#D97706"
                    strokeWidth="13"
                    strokeDasharray={`${pendingLen} ${circ}`}
                    strokeDashoffset={-verifiedLen}
                    transform="rotate(-90 60 60)"
                  />
                )}
                {totalDocs > 0 && failedLen > 0 && (
                  <circle
                    cx="60"
                    cy="60"
                    r={r}
                    fill="none"
                    stroke="#DC2626"
                    strokeWidth="13"
                    strokeDasharray={`${failedLen} ${circ}`}
                    strokeDashoffset={-(verifiedLen + pendingLen)}
                    transform="rotate(-90 60 60)"
                  />
                )}
                <text
                  x="60"
                  y="56"
                  textAnchor="middle"
                  fontSize="22"
                  fontWeight="750"
                  fill="#0F172A"
                >
                  {totalDocs}
                </text>
                <text
                  x="60"
                  y="73"
                  textAnchor="middle"
                  fontSize="10"
                  fontWeight="600"
                  fill="#64748B"
                >
                  DOCS
                </text>
              </svg>
            </div>

            <div className="donut-breakdown">
              <div className="donut-metric">
                <span className="donut-dot donut-dot--verified" />
                <span>Verified documents</span>
                <strong>{verifiedDocs}</strong>
              </div>
              <div className="donut-metric">
                <span className="donut-dot donut-dot--pending" />
                <span>Needs review</span>
                <strong>{pendingDocs}</strong>
              </div>
              {failedDocs > 0 && (
                <div className="donut-metric">
                  <span className="donut-dot donut-dot--failed" />
                  <span>Failed / other</span>
                  <strong>{failedDocs}</strong>
                </div>
              )}
              <div className="donut-divider" />
              <div className="donut-metric">
                <span className="donut-dot donut-dot--tasks" />
                <span>Follow-up tasks</span>
                <strong>
                  {tasksStatus === 'ready'
                    ? `${openTasks} open · ${completedTasks} done`
                    : '—'}
                </strong>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
