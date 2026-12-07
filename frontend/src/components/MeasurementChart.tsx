import { useMemo, useState } from 'react';
import type { Observation } from '../services/api';
import {
  CANONICAL_MEASURES,
  MEASURE_LABELS,
  MEASURE_UNITS,
  formatDateTime,
  formatMeasureName,
  formatShortDate,
  formatSignedDelta,
  formatSourceName,
  formatTrustLabel,
} from '../utils/format';

export type ChartRangeKey = '7d' | '30d' | '90d' | 'all';

const RANGE_OPTIONS: { key: ChartRangeKey; label: string; days: number | null }[] = [
  { key: '7d', label: '7 days', days: 7 },
  { key: '30d', label: '30 days', days: 30 },
  { key: '90d', label: '90 days', days: 90 },
  { key: 'all', label: 'All available', days: null },
];

const DAY_MS = 86_400_000;

export function filterObservationsByRange(
  points: Observation[],
  range: ChartRangeKey,
): { filtered: Observation[]; referenceIso: string | null } {
  if (points.length === 0) {
    return { filtered: [], referenceIso: null };
  }
  const sorted = [...points].sort(
    (a, b) => Date.parse(a.measured_at) - Date.parse(b.measured_at),
  );
  const latestPoint = sorted[sorted.length - 1]!;
  const referenceIso = latestPoint.measured_at;
  const referenceMs = Date.parse(referenceIso);
  const opt = RANGE_OPTIONS.find((o) => o.key === range);
  if (!opt || opt.days === null || Number.isNaN(referenceMs)) {
    return { filtered: sorted, referenceIso };
  }
  const cutoffMs = referenceMs - opt.days * DAY_MS;
  const filtered = sorted.filter((p) => {
    const t = Date.parse(p.measured_at);
    return !Number.isNaN(t) && t >= cutoffMs && t <= referenceMs;
  });
  return { filtered, referenceIso };
}

export function MeasurementChart({
  rows,
  hasMore = false,
}: {
  rows: Observation[];
  hasMore?: boolean;
}) {
  const availableTypes = useMemo(() => {
    const present = new Set(rows.map((r) => r.measure_type));
    const ordered: string[] = [...CANONICAL_MEASURES];
    for (const r of rows) {
      if (!ordered.includes(r.measure_type)) {
        ordered.push(r.measure_type);
      }
    }
    return { present, ordered };
  }, [rows]);

  const firstPopulatedMeasure = useMemo(() => {
    for (const m of CANONICAL_MEASURES) {
      if (availableTypes.present.has(m)) return m;
    }
    return rows[0]?.measure_type ?? 'systolic_bp';
  }, [availableTypes, rows]);

  const [selectedMeasure, setSelectedMeasure] = useState<string>('');
  const [userChangedMeasure, setUserChangedMeasure] = useState(false);
  const [range, setRange] = useState<ChartRangeKey>('all');
  const [activePointId, setActivePointId] = useState<string | null>(null);

  const hasBothBp =
    availableTypes.present.has('systolic_bp') &&
    availableTypes.present.has('diastolic_bp');

  const activeMeasure =
    userChangedMeasure && selectedMeasure
      ? selectedMeasure
      : selectedMeasure &&
          (selectedMeasure === 'bp_combined'
            ? hasBothBp
            : availableTypes.present.has(selectedMeasure))
        ? selectedMeasure
        : firstPopulatedMeasure;

  const isCombinedBp = activeMeasure === 'bp_combined';

  const seriesAll = useMemo(() => {
    if (isCombinedBp) {
      return rows.filter(
        (r) => r.measure_type === 'systolic_bp' || r.measure_type === 'diastolic_bp',
      );
    }
    return rows.filter((r) => r.measure_type === activeMeasure);
  }, [rows, activeMeasure, isCombinedBp]);

  const { filtered: filteredAll, referenceIso } = useMemo(
    () => filterObservationsByRange(seriesAll, range),
    [seriesAll, range],
  );

  const primarySeries = useMemo(
    () =>
      isCombinedBp
        ? filteredAll.filter((r) => r.measure_type === 'systolic_bp')
        : filteredAll,
    [filteredAll, isCombinedBp],
  );

  const secondarySeries = useMemo(
    () =>
      isCombinedBp
        ? filteredAll.filter((r) => r.measure_type === 'diastolic_bp')
        : [],
    [filteredAll, isCombinedBp],
  );

  const unit =
    filteredAll[0]?.unit ||
    seriesAll[0]?.unit ||
    MEASURE_UNITS[isCombinedBp ? 'systolic_bp' : activeMeasure] ||
    '';

  const measureLabel = isCombinedBp
    ? 'Blood pressure (Systolic & Diastolic)'
    : formatMeasureName(activeMeasure);

  const latest =
    primarySeries.length > 0 ? primarySeries[primarySeries.length - 1] : undefined;
  const previous =
    primarySeries.length > 1 ? primarySeries[primarySeries.length - 2] : undefined;
  const signedDelta =
    latest && previous
      ? Number((latest.value - previous.value).toFixed(2))
      : null;

  const inspectedPoint = useMemo(() => {
    if (activePointId) {
      const match = filteredAll.find((p) => p.id === activePointId);
      if (match) return match;
    }
    return latest ?? filteredAll[filteredAll.length - 1] ?? null;
  }, [activePointId, filteredAll, latest]);

  // SVG coordinate geometry — wide 960px coordinate canvas so chart fills container edge-to-edge
  const width = 960;
  const height = 288;
  const padLeft = 56;
  const padRight = 36;
  const padTop = 34;
  const padBottom = 42;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const allValues = filteredAll.map((p) => p.value);
  const rawMin = allValues.length > 0 ? Math.min(...allValues) : 0;
  const rawMax = allValues.length > 0 ? Math.max(...allValues) : 100;
  const spread = rawMax - rawMin;
  const padVal = spread === 0 ? Math.max(Math.abs(rawMax) * 0.1, 5) : spread * 0.15;
  const yMin = Math.floor(rawMin - padVal);
  const yMax = Math.ceil(rawMax + padVal);
  const yRange = Math.max(yMax - yMin, 1);

  const yTicks = [0, 1, 2, 3].map((idx) => {
    const ratio = idx / 3;
    const val = Math.round(yMax - ratio * yRange);
    const y = padTop + ratio * plotH;
    return { val, y };
  });

  const toY = (val: number) => padTop + ((yMax - val) / yRange) * plotH;
  const toX = (idx: number, count: number) =>
    count <= 1 ? padLeft + plotW / 2 : padLeft + (idx / (count - 1)) * plotW;

  const primaryCoords = primarySeries.map((pt, idx) => ({
    pt,
    x: toX(idx, primarySeries.length),
    y: toY(pt.value),
  }));

  const secondaryCoords = secondarySeries.map((pt, idx) => ({
    pt,
    x: toX(idx, secondarySeries.length),
    y: toY(pt.value),
  }));

  const primaryPolyline = primaryCoords
    .map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`)
    .join(' ');
  const secondaryPolyline = secondaryCoords
    .map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`)
    .join(' ');

  return (
    <div className="chart-panel" data-testid="measurement-chart">
      <div className="chart-toolbar">
        <div className="chart-measure-controls">
          <label className="chart-select-label">
            <span>Measurement series</span>
            <select
              aria-label="Measurement series"
              value={activeMeasure}
              onChange={(e) => {
                setSelectedMeasure(e.target.value);
                setUserChangedMeasure(true);
                setActivePointId(null);
              }}
            >
              {CANONICAL_MEASURES.map((m) => (
                <option key={m} value={m}>
                  {MEASURE_LABELS[m]} ({MEASURE_UNITS[m]})
                </option>
              ))}
              {hasBothBp && (
                <option value="bp_combined">
                  Blood pressure · Systolic &amp; Diastolic (mmHg)
                </option>
              )}
              {availableTypes.ordered
                .filter(
                  (m) => !(CANONICAL_MEASURES as readonly string[]).includes(m),
                )
                .map((m) => (
                  <option key={m} value={m}>
                    {formatMeasureName(m)}
                  </option>
                ))}
            </select>
          </label>

          <div
            className="chart-pill-tabs"
            role="group"
            aria-label="Quick measurement selector"
          >
            {CANONICAL_MEASURES.map((m) => {
              const count = rows.filter((r) => r.measure_type === m).length;
              return (
                <button
                  key={m}
                  type="button"
                  className={`chart-pill ${activeMeasure === m ? 'chart-pill--active' : ''}`}
                  onClick={() => {
                    setSelectedMeasure(m);
                    setUserChangedMeasure(true);
                    setActivePointId(null);
                  }}
                >
                  {MEASURE_LABELS[m]}
                  <span className="chart-pill__count">{count}</span>
                </button>
              );
            })}
            {hasBothBp && (
              <button
                type="button"
                className={`chart-pill ${isCombinedBp ? 'chart-pill--active' : ''}`}
                onClick={() => {
                  setSelectedMeasure('bp_combined');
                  setUserChangedMeasure(true);
                  setActivePointId(null);
                }}
              >
                Combined BP (mmHg)
              </button>
            )}
          </div>
        </div>

        <div className="chart-range-controls">
          <span className="chart-range-label">Time window</span>
          <div className="chart-range-group" role="group" aria-label="Date range">
            {RANGE_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                className={`chart-range-btn ${range === opt.key ? 'chart-range-btn--active' : ''}`}
                aria-pressed={range === opt.key}
                onClick={() => setRange(opt.key)}
              >
                {opt.label}
              </button>
            ))}
          </div>
          {referenceIso && (
            <small className="chart-ref-date">
              Reference date: <strong>{formatShortDate(referenceIso)}</strong> (latest
              recorded)
            </small>
          )}
        </div>
      </div>

      {/* KPI Summary Strip */}
      <div className="chart-kpi-strip">
        <div className="chart-kpi-card">
          <small>LATEST RECORDED</small>
          <strong>
            {latest ? `${latest.value} ${latest.unit}` : 'No data in window'}
          </strong>
          <span>
            {latest ? `Recorded ${formatShortDate(latest.measured_at)}` : measureLabel}
          </span>
        </div>
        <div className="chart-kpi-card">
          <small>PREVIOUS RECORDED</small>
          <strong>
            {previous ? `${previous.value} ${previous.unit}` : 'Unavailable'}
          </strong>
          <span>
            {previous
              ? `Recorded ${formatShortDate(previous.measured_at)}`
              : 'Requires 2+ points in window'}
          </span>
        </div>
        <div className="chart-kpi-card">
          <small>SIGNED CHANGE (LATEST VS PREVIOUS)</small>
          <strong>
            {signedDelta !== null ? formatSignedDelta(signedDelta, unit) : 'Unavailable'}
          </strong>
          <span>
            {signedDelta !== null
              ? 'Recorded difference (descriptive only)'
              : 'Single or empty series'}
          </span>
        </div>
        <div className="chart-kpi-card">
          <small>SERIES COVERAGE</small>
          <strong>
            {filteredAll.length} of {seriesAll.length} point
            {seriesAll.length === 1 ? '' : 's'}
          </strong>
          <span>
            {hasMore
              ? 'Loaded page only · more history available below'
              : 'All loaded records included'}
          </span>
        </div>
      </div>

      {/* Empty State */}
      {filteredAll.length === 0 ? (
        <div className="chart-empty-state" role="status">
          <strong>No recorded {measureLabel.toLowerCase()} measurements in this window</strong>
          <p>
            {seriesAll.length > 0
              ? `There are ${seriesAll.length} recorded ${measureLabel.toLowerCase()} measurement(s) outside the selected ${range} window. Choose "All available" to view the full series.`
              : `No ${measureLabel.toLowerCase()} observations have been recorded in the loaded dataset. Select another measurement series above.`}
          </p>
        </div>
      ) : (
        <>
          {primarySeries.length === 1 && (
            <div className="chart-single-banner" role="note">
              Single recorded measurement in this window ({primarySeries[0]!.value}{' '}
              {primarySeries[0]!.unit} on {formatShortDate(primarySeries[0]!.measured_at)}
              ). At least two measurements are required to compute a change over time.
            </div>
          )}

          <div className="chart-canvas-wrap">
            <svg
              viewBox={`0 0 ${width} ${height}`}
              role="img"
              aria-label={`${measureLabel} longitudinal series (${unit})`}
              className="chart-svg"
            >
              <defs>
                <linearGradient id="chartTealArea" x1="0%" y1="0%" x2="0%" y2="100%">
                  <stop offset="0%" stopColor="rgba(15, 118, 110, 0.24)" />
                  <stop offset="100%" stopColor="rgba(15, 118, 110, 0.01)" />
                </linearGradient>
              </defs>

              {/* Horizontal grid lines and Y-axis ticks */}
              {yTicks.map((tick, idx) => (
                <g key={idx}>
                  <line
                    x1={padLeft}
                    y1={tick.y}
                    x2={width - padRight}
                    y2={tick.y}
                    stroke={idx === yTicks.length - 1 ? '#CBD5E1' : '#E2E8F0'}
                    strokeDasharray={idx === yTicks.length - 1 ? undefined : '4 4'}
                    strokeWidth="1"
                  />
                  <text
                    x={padLeft - 10}
                    y={tick.y + 4}
                    textAnchor="end"
                    fontSize="11.5"
                    fill="#475569"
                    fontWeight="600"
                  >
                    {tick.val}
                  </text>
                </g>
              ))}

              {/* Subtle vertical guide hairlines for plotted dates */}
              {primaryCoords.map(({ pt, x }) => (
                <line
                  key={`vg-${pt.id}`}
                  x1={x}
                  y1={padTop}
                  x2={x}
                  y2={padTop + plotH}
                  stroke={inspectedPoint?.id === pt.id ? '#99F6E4' : '#F1F5F9'}
                  strokeDasharray={inspectedPoint?.id === pt.id ? '3 3' : undefined}
                  strokeWidth={inspectedPoint?.id === pt.id ? '1.5' : '1'}
                />
              ))}

              {/* Y-axis unit label */}
              <rect
                x={8}
                y={padTop - 22}
                width={42}
                height={18}
                rx={5}
                fill="#F1F5F9"
              />
              <text
                x={29}
                y={padTop - 9}
                textAnchor="middle"
                fontSize="10.5"
                fontWeight="700"
                fill="#475569"
              >
                {unit}
              </text>

              {/* Soft gradient area fill & connecting lines (linear segments only — no artificial smoothing) */}
              {primaryCoords.length > 1 && (
                <polygon
                  fill="url(#chartTealArea)"
                  points={`${primaryCoords[0]!.x.toFixed(1)},${(padTop + plotH).toFixed(1)} ${primaryPolyline} ${primaryCoords[primaryCoords.length - 1]!.x.toFixed(1)},${(padTop + plotH).toFixed(1)}`}
                />
              )}
              {primaryCoords.length > 1 && (
                <polyline
                  fill="none"
                  stroke="#0F766E"
                  strokeWidth="3"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  points={primaryPolyline}
                />
              )}
              {secondaryCoords.length > 1 && (
                <polyline
                  fill="none"
                  stroke="#0369A1"
                  strokeWidth="2.5"
                  strokeDasharray="6 4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  points={secondaryPolyline}
                />
              )}

              {/* X-axis date labels */}
              {primaryCoords.map(({ pt, x }, idx) => {
                const showLabel =
                  primaryCoords.length <= 6 ||
                  idx === 0 ||
                  idx === primaryCoords.length - 1 ||
                  idx % Math.ceil(primaryCoords.length / 5) === 0;
                if (!showLabel) return null;
                return (
                  <text
                    key={`x-${pt.id}`}
                    x={x}
                    y={height - 14}
                    textAnchor="middle"
                    fontSize="11.5"
                    fill="#475569"
                    fontWeight="600"
                  >
                    {formatShortDate(pt.measured_at)}
                  </text>
                );
              })}

              {/* Primary Series Data Points with crisp floating value badges */}
              {primaryCoords.map(({ pt, x, y }) => {
                const isVerified = pt.trust_level === 'doctor_verified';
                const isSelected = inspectedPoint?.id === pt.id;
                const valueText = String(pt.value);
                const pillW = Math.max(36, valueText.length * 8 + 16);
                return (
                  <g
                    key={pt.id}
                    role="button"
                    tabIndex={0}
                    aria-label={`${formatMeasureName(pt.measure_type)}: ${pt.value} ${pt.unit} on ${formatShortDate(pt.measured_at)} (${formatTrustLabel(pt.trust_level)})`}
                    className="chart-point-group"
                    onMouseEnter={() => setActivePointId(pt.id)}
                    onFocus={() => setActivePointId(pt.id)}
                    onClick={() => setActivePointId(pt.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setActivePointId(pt.id);
                      }
                    }}
                  >
                    {isSelected && (
                      <circle
                        cx={x}
                        cy={y}
                        r={12}
                        fill={isVerified ? 'rgba(15, 118, 110, 0.18)' : 'rgba(217, 119, 6, 0.18)'}
                      />
                    )}
                    <circle
                      cx={x}
                      cy={y}
                      r={isVerified ? 6.5 : 6}
                      fill={isVerified ? '#0F766E' : '#FFFFFF'}
                      stroke={isVerified ? '#0A222E' : '#D97706'}
                      strokeWidth="2.5"
                    />
                    <rect
                      x={x - pillW / 2}
                      y={y - 31}
                      width={pillW}
                      height={20}
                      rx={6}
                      fill={isSelected ? '#0A222E' : '#FFFFFF'}
                      stroke={isSelected ? '#0A222E' : '#CBD5E1'}
                      strokeWidth="1"
                    />
                    <text
                      x={x}
                      y={y - 17}
                      textAnchor="middle"
                      fontSize="11.5"
                      fontWeight="700"
                      fill={isSelected ? '#FFFFFF' : '#0F172A'}
                    >
                      {pt.value}
                    </text>
                  </g>
                );
              })}

              {/* Secondary Series Data Points (Diastolic when combined BP is active) */}
              {secondaryCoords.map(({ pt, x, y }) => {
                const isVerified = pt.trust_level === 'doctor_verified';
                const isSelected = inspectedPoint?.id === pt.id;
                return (
                  <g
                    key={pt.id}
                    role="button"
                    tabIndex={0}
                    aria-label={`${formatMeasureName(pt.measure_type)}: ${pt.value} ${pt.unit} on ${formatShortDate(pt.measured_at)} (${formatTrustLabel(pt.trust_level)})`}
                    className="chart-point-group"
                    onMouseEnter={() => setActivePointId(pt.id)}
                    onFocus={() => setActivePointId(pt.id)}
                    onClick={() => setActivePointId(pt.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setActivePointId(pt.id);
                      }
                    }}
                  >
                    {isSelected && (
                      <circle cx={x} cy={y} r={9} fill="rgba(13, 148, 136, 0.16)" />
                    )}
                    <circle
                      cx={x}
                      cy={y}
                      r={4.8}
                      fill={isVerified ? '#0D9488' : '#FFFFFF'}
                      stroke="#0D9488"
                      strokeWidth="2"
                    />
                    <text
                      x={x}
                      y={y + 17}
                      textAnchor="middle"
                      fontSize="10.5"
                      fontWeight="600"
                      fill="#0D9488"
                    >
                      {pt.value}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>

          {/* Interactive Point Inspector + Legend */}
          <div className="chart-footer-bar">
            {inspectedPoint ? (
              <div className="chart-inspector" aria-live="polite">
                <span className="chart-inspector__tag">Selected point</span>
                <strong>
                  {formatMeasureName(inspectedPoint.measure_type)}:{' '}
                  {inspectedPoint.value} {inspectedPoint.unit}
                </strong>
                <span>{formatDateTime(inspectedPoint.measured_at)}</span>
                <span>Source: {formatSourceName(inspectedPoint.source)}</span>
                <span
                  className={`status ${
                    inspectedPoint.trust_level === 'doctor_verified'
                      ? 'status--ok'
                      : 'status--warn'
                  }`}
                >
                  {formatTrustLabel(inspectedPoint.trust_level)}
                </span>
              </div>
            ) : (
              <div className="chart-inspector">
                <span>Hover or focus any plotted point to inspect its provenance.</span>
              </div>
            )}

            <div className="chart-legend" aria-label="Chart provenance legend">
              <span>
                <i className="legend-dot legend-dot--verified" /> Doctor-verified
              </span>
              <span>
                <i className="legend-dot legend-dot--self" /> Self-reported (amber ring)
              </span>
              {isCombinedBp && (
                <span>
                  <i className="legend-line legend-line--dia" /> Diastolic (dashed teal)
                </span>
              )}
            </div>
          </div>

          {/* Accessible Tabular Alternative */}
          <details className="tech-details chart-table-details">
            <summary>
              Accessible tabular series data ({filteredAll.length} recorded measurement
              {filteredAll.length === 1 ? '' : 's'})
            </summary>
            <div className="table-wrap" style={{ marginTop: '10px' }}>
              <table>
                <thead>
                  <tr>
                    <th>DATE &amp; TIME</th>
                    <th>MEASUREMENT</th>
                    <th>VALUE</th>
                    <th>SOURCE</th>
                    <th>PROVENANCE</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAll.map((pt) => (
                    <tr key={`tab-${pt.id}`}>
                      <td>{formatDateTime(pt.measured_at)}</td>
                      <td>{formatMeasureName(pt.measure_type)}</td>
                      <td>
                        <strong>
                          {pt.value} {pt.unit}
                        </strong>
                      </td>
                      <td>{formatSourceName(pt.source)}</td>
                      <td>{formatTrustLabel(pt.trust_level)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
