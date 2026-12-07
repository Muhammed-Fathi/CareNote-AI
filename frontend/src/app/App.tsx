import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  api,
  type Extraction,
  type Fact,
  type FactVerificationEvidence,
  type Observation,
  type Patient,
  type Session,
  type Timeline,
  type VerifyInput,
} from '../services/api';
import { workflow, type DocumentMeta, type Task } from '../services/workflow';
import { DashboardCharts } from '../components/DashboardCharts';
import { MeasurementChart } from '../components/MeasurementChart';
import { FollowUps, WorkflowPanel } from '../components/WorkflowPanel';
import {
  formatDateTime,
  formatDisplayName,
  formatFactValueUnit,
  formatFieldName,
  formatMeasureName,
  formatSourceName,
  formatTrustLabel,
} from '../utils/format';
import '../styles.css';

type Section =
  | 'overview'
  | 'patients'
  | 'timeline'
  | 'documents'
  | 'checkin'
  | 'workflow'
  | 'tasks';

const labels: Record<Section, string> = {
  overview: 'Overview',
  patients: 'Patients',
  timeline: 'Patient Timeline',
  documents: 'Documents',
  checkin: 'Check-ins',
  workflow: 'AI Follow-up',
  tasks: 'Follow-up Tasks',
};

function NavIcon({
  name,
}: {
  name:
    | Section
    | 'brand'
    | 'logout'
    | 'search'
    | 'calendar'
    | 'shield'
    | 'chevron';
}) {
  const common = {
    width: 18,
    height: 18,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.85,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    'aria-hidden': true,
  };
  switch (name) {
    case 'brand':
      return (
        <svg
          width={22}
          height={22}
          viewBox="0 0 36 36"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M18 28.5s-8.5-5.3-8.5-12.1c0-3 2.3-5.4 5.2-5.4 1.6 0 3.1.8 3.3 2 .2-1.2 1.7-2 3.3-2 2.9 0 5.2 2.4 5.2 5.4 0 6.8-8.5 12.1-8.5 12.1Z"
            fill="#FFFFFF"
            fillOpacity="0.16"
            stroke="#FFFFFF"
            strokeWidth="1.7"
            strokeLinejoin="round"
          />
          <path
            d="M10.5 17.5h3.8l1.6-3.4 2.4 6.2 1.9-3.8 1.4 1h3.9"
            stroke="#FFFFFF"
            strokeWidth="2.1"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
    case 'overview':
      return (
        <svg {...common}>
          <rect x="3" y="3" width="8" height="9" rx="2" />
          <rect x="13" y="3" width="8" height="5" rx="2" />
          <rect x="13" y="10" width="8" height="11" rx="2" />
          <rect x="3" y="14" width="8" height="7" rx="2" />
        </svg>
      );
    case 'patients':
      return (
        <svg {...common}>
          <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
          <circle cx="9" cy="7" r="3.5" />
          <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
          <path d="M16 3.5a3.5 3.5 0 0 1 0 7" />
        </svg>
      );
    case 'timeline':
      return (
        <svg {...common}>
          <path d="M3 12h3.5l2.5-6.5 4 13 3-8.5 2 2H21" />
          <circle cx="19" cy="6" r="1.5" fill="currentColor" stroke="none" />
        </svg>
      );
    case 'documents':
      return (
        <svg {...common}>
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <polyline points="14 2 14 8 20 8" />
          <path d="m9 15 2 2 4-4" />
        </svg>
      );
    case 'checkin':
      return (
        <svg {...common}>
          <path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" />
          <rect x="9" y="3" width="6" height="4" rx="1" />
          <path d="M9 14h2l1.5-2.5L14 16l1.5-2H17" />
        </svg>
      );
    case 'workflow':
      return (
        <svg {...common}>
          <circle cx="6" cy="6" r="2.75" />
          <circle cx="18" cy="6" r="2.75" />
          <circle cx="12" cy="18" r="2.75" />
          <path d="M8.4 7.6 10.6 15.3M15.6 7.6l-2.2 7.7M8.8 6h6.4" />
        </svg>
      );
    case 'tasks':
      return (
        <svg {...common}>
          <rect x="3" y="4" width="18" height="17" rx="2.5" />
          <path d="m8 12.5 2.5 2.5 5.5-5.5" />
        </svg>
      );
    case 'logout':
      return (
        <svg {...common}>
          <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
          <polyline points="16 17 21 12 16 7" />
          <line x1="21" y1="12" x2="9" y2="12" />
        </svg>
      );
    case 'search':
      return (
        <svg {...common} width={15} height={15}>
          <circle cx="11" cy="11" r="7.5" />
          <line x1="21" y1="21" x2="16.65" y2="16.65" />
        </svg>
      );
    case 'calendar':
      return (
        <svg {...common} width={14} height={14}>
          <rect x="3" y="4" width="18" height="18" rx="2" />
          <line x1="16" y1="2" x2="16" y2="6" />
          <line x1="8" y1="2" x2="8" y2="6" />
          <line x1="3" y1="10" x2="21" y2="10" />
        </svg>
      );
    case 'shield':
      return (
        <svg {...common} width={14} height={14}>
          <path d="M12 2.5 20 6v6c0 5.2-3.4 9.2-8 10.5-4.6-1.3-8-5.3-8-10.5V6l8-3.5Z" />
          <path d="m9.5 12 1.8 1.8 3.5-3.8" />
        </svg>
      );
    case 'chevron':
      return (
        <svg {...common} width={13} height={13}>
          <polyline points="9 18 15 12 9 6" />
        </svg>
      );
  }
}

const message = (e: unknown) => (e instanceof Error ? e.message : 'Request failed.');

const field = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === 'string' ? value : '';
};

function Status({ children }: { children: string }) {
  const normalized = children.toLowerCase();
  const tone =
    normalized.includes('verified') && !normalized.includes('not doctor-verified')
      ? 'ok'
      : normalized.includes('completed') || normalized.includes('assigned')
        ? 'ok'
        : normalized.includes('failed') || normalized.includes('rejected')
          ? 'danger'
          : normalized.includes('pending') ||
              normalized.includes('self-reported') ||
              normalized.includes('self_reported')
            ? 'warn'
            : 'neutral';
  return (
    <span className={`status status--${tone}`}>{children.replaceAll('_', ' ')}</span>
  );
}

function Brand() {
  return (
    <div className="brand">
      <span className="brand-icon">
        <NavIcon name="brand" />
      </span>
      <span className="brand-text">
        <span className="brand-title">
          Care<span className="brand-accent">Note</span> AI
        </span>
        <small>Care Coordination &amp; Follow-Up Workspace</small>
      </span>
    </div>
  );
}

function Login({
  onLogin,
  expired,
}: {
  onLogin: (s: Session) => void;
  expired: boolean;
}) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const lock = useRef(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (lock.current) return;
    const d = new FormData(e.currentTarget);
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      onLogin(await api.login(field(d, 'username').trim(), field(d, 'password')));
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="login-layout">
      <aside className="login-story">
        <Brand />
        <div className="login-story__body">
          <div className="eyebrow light">ACADEMIC CARE COORDINATION PLATFORM</div>
          <h1>Evidence-grounded care coordination.</h1>
          <p>
            Review longitudinal patient measurements, verify laboratory documents against
            original source files, and finalize clinician-approved follow-up summaries.
          </p>

          <div className="login-artwork" aria-hidden="true">
            <div className="login-preview-card">
              <div className="login-preview-card__top">
                <span>Longitudinal Evidence Preview</span>
                <span className="login-preview-pill">Human-in-the-loop</span>
              </div>
              <svg viewBox="0 0 420 140" className="login-artwork__svg">
                <defs>
                  <linearGradient id="cnLineGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                    <stop offset="0%" stopColor="#5EEAD4" />
                    <stop offset="100%" stopColor="#38BDF8" />
                  </linearGradient>
                  <linearGradient id="cnAreaPreview" x1="0%" y1="0%" x2="0%" y2="100%">
                    <stop offset="0%" stopColor="rgba(94, 234, 212, 0.25)" />
                    <stop offset="100%" stopColor="rgba(94, 234, 212, 0)" />
                  </linearGradient>
                </defs>
                <line x1="20" y1="32" x2="400" y2="32" stroke="rgba(255,255,255,0.08)" strokeDasharray="4 4" />
                <line x1="20" y1="70" x2="400" y2="70" stroke="rgba(255,255,255,0.08)" strokeDasharray="4 4" />
                <line x1="20" y1="108" x2="400" y2="108" stroke="rgba(255,255,255,0.08)" strokeDasharray="4 4" />
                <polygon
                  fill="url(#cnAreaPreview)"
                  points="36,100 124,80 212,56 300,64 384,38 384,120 36,120"
                />
                <polyline
                  fill="none"
                  stroke="url(#cnLineGrad)"
                  strokeWidth="3"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  points="36,100 124,80 212,56 300,64 384,38"
                />
                <circle cx="36" cy="100" r="5" fill="#0A222E" stroke="#5EEAD4" strokeWidth="2.5" />
                <circle cx="124" cy="80" r="5" fill="#0A222E" stroke="#5EEAD4" strokeWidth="2.5" />
                <circle cx="212" cy="56" r="5.5" fill="#14B8A6" stroke="#FFFFFF" strokeWidth="2" />
                <circle cx="300" cy="64" r="5" fill="#0A222E" stroke="#38BDF8" strokeWidth="2.5" />
                <circle cx="384" cy="38" r="6" fill="#14B8A6" stroke="#FFFFFF" strokeWidth="2" />
              </svg>
            </div>
            <div className="login-pillars">
              <div className="login-pillar">
                <strong>Source-Verified Documents</strong>
                <span>PDF &amp; OCR facts linked to page and span provenance</span>
              </div>
              <div className="login-pillar">
                <strong>Clinician Approval Boundary</strong>
                <span>Mandatory human review before patient-visible output</span>
              </div>
            </div>
          </div>
        </div>
        <div className="story-bottom">
          Academic prototype • Synthetic data • Not for clinical use
        </div>
      </aside>

      <main className="login-main">
        <div className="login-card">
          <div className="eyebrow">AUTHENTICATED WORKSPACE</div>
          <h2>Sign in to CareNote AI</h2>
          <p>Enter your clinician or patient credentials to access your assigned workspace.</p>
          {expired && (
            <div className="error" role="alert">
              Your session expired or is no longer valid. Please sign in again.
            </div>
          )}
          <form
            onSubmit={(e) => {
              void submit(e);
            }}
          >
            <label>
              Username
              <input
                name="username"
                autoComplete="username"
                placeholder="Enter username"
                required
              />
            </label>
            <div className="password-field-group">
              <label>
                Password
                <input
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="••••••••••••"
                  required
                />
              </label>
              <button
                type="button"
                className="password-toggle"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                onClick={() => setShowPassword((v) => !v)}
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
            <button type="submit" disabled={busy}>
              {busy ? 'Signing in…' : 'Sign in'} <span aria-hidden="true">→</span>
            </button>
          </form>
          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}
          <div className="login-notice" role="note">
            <strong>Academic prototype • Synthetic data • Not for clinical use.</strong>{' '}
            <span>EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE</span>
          </div>
        </div>
      </main>
    </div>
  );
}

function Observations({ rows }: { rows: Observation[] }) {
  if (!rows.length) return <div className="empty">No observations recorded.</div>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>MEASUREMENT</th>
            <th>VALUE</th>
            <th>RECORDED</th>
            <th>SOURCE</th>
            <th>PROVENANCE</th>
            <th>DATA CHECK</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((o) => (
            <tr id={`observation-${o.id}`} key={o.id}>
              <td>
                <strong>{formatMeasureName(o.measure_type)}</strong>
                <small className="cell-sub">{o.measure_type}</small>
              </td>
              <td>
                <strong className="metric-value">{o.value}</strong>{' '}
                <span className="metric-unit">{o.unit}</span>
              </td>
              <td>{formatDateTime(o.measured_at)}</td>
              <td>{formatSourceName(o.source)}</td>
              <td>
                <Status>{formatTrustLabel(o.trust_level)}</Status>
              </td>
              <td>
                <span className="validation-tag">{o.validation}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Upload({
  token,
  onSaved,
}: {
  token: string;
  onSaved: () => void;
}) {
  const [result, setResult] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (lock.current) return;
    const form = e.currentTarget;
    const file = new FormData(form).get('file');
    if (!(file instanceof File) || !file.size) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      const r = await api.upload(token, file);
      setResult(`Uploaded document (${r.status.replaceAll('_', ' ')})`);
      form.reset();
      onSaved();
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="card">
      <div className="card-title">
        <div>
          <div className="eyebrow">DOCUMENT INGESTION</div>
          <h3>Upload lab document</h3>
          <p>Accepted formats: PDF, PNG, or JPEG (maximum 10 MB).</p>
        </div>
      </div>
      <form
        onSubmit={(e) => {
          void submit(e);
        }}
        className="actions"
      >
        <label style={{ flex: 1, marginBottom: 0 }}>
          Document file
          <input
            type="file"
            name="file"
            accept=".pdf,image/png,image/jpeg"
            required
          />
        </label>
        <button disabled={busy}>{busy ? 'Uploading…' : 'Upload document'}</button>
      </form>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {result && (
        <p role="status" className="feedback">
          {result}
        </p>
      )}
      <p className="subtle">
        Uploaded documents remain unverified until your assigned doctor inspects the original file
        and reviews extracted facts.
      </p>
    </div>
  );
}

export function FactReview({
  fact,
  token,
  documentId,
  refresh,
  onVerified,
  verificationEvidence,
  onDecisionRecorded,
}: {
  fact: Fact;
  token: string;
  documentId: string;
  refresh: () => Promise<void>;
  onVerified?: () => void;
  verificationEvidence?: FactVerificationEvidence | undefined;
  onDecisionRecorded?: (
    factId: string,
    verification?: FactVerificationEvidence,
  ) => void;
}) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [recordedVerification, setRecordedVerification] = useState<
    FactVerificationEvidence | undefined
  >(undefined);
  const lock = useRef(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (lock.current) return;
    const d = new FormData(e.currentTarget);
    const decision = field(d, 'decision') as VerifyInput['decision'];
    const optional = (key: string) => field(d, key).trim() || undefined;
    const body: VerifyInput = {
      fact_id: fact.fact_id,
      decision,
      source_image_compared: d.has('compared'),
      corrected_value: optional('corrected_value'),
      corrected_unit: optional('corrected_unit'),
      confirmed_value: optional('confirmed_value'),
      confirmed_unit: optional('confirmed_unit'),
      reason: optional('reason'),
    };
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      const res = await api.verify(token, documentId, body);
      const v =
        res && typeof res === 'object' && 'verification' in res && res.verification
          ? res.verification
          : undefined;
      if (v) {
        setRecordedVerification(v);
        onDecisionRecorded?.(fact.fact_id, v);
      }
      await refresh();
      onVerified?.();
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  const isPending = fact.verification_status === 'pending';
  const explicitVerification =
    fact.verification ?? verificationEvidence ?? recordedVerification;
  const actualDecision = explicitVerification?.decision || fact.verification_status;
  const sourceComparisonCompleted =
    explicitVerification?.source_image_compared === true;
  const displayValue = formatFactValueUnit(
    fact.field_name,
    fact.normalized_value ?? fact.raw_text,
    fact.unit,
  );

  return (
    <div className={`fact fact-review-card fact-review-card--${fact.verification_status}`}>
      <div className="fact-head">
        <div>
          <span className="fact-field-label">{formatFieldName(fact.field_name)}</span>
          <strong className="fact-primary-value">{displayValue}</strong>
        </div>
        <Status>{fact.verification_status}</Status>
      </div>

      <div className="evidence">
        <div className="evidence-summary-row">
          <span>
            Extractor: <strong>{fact.evidence.extractor || 'unavailable'}</strong>
          </span>
          <span>
            Page:{' '}
            <strong>
              {fact.evidence.page_index == null ? 'unavailable' : fact.evidence.page_index + 1}
            </strong>
          </span>
          {fact.quality_flags && fact.quality_flags.length > 0 && (
            <span>
              Quality flags: <strong>{fact.quality_flags.join(', ')}</strong>
            </span>
          )}
        </div>
        <div className="evidence-excerpt">
          {fact.evidence.raw_text || fact.raw_text || 'Evidence text unavailable.'}
        </div>
        <details className="tech-inline">
          <summary>Technical details (span &amp; fact ID)</summary>
          <span>
            Fact ID: {fact.fact_id} · span {fact.evidence.char_start ?? '—'}–
            {fact.evidence.char_end ?? '—'}
          </span>
        </details>
      </div>

      {/* P1-C: Only show action-required source confirmation warning while the fact is genuinely pending */}
      {isPending && fact.requires_source_confirmation && (
        <p className="warning">
          Source confirmation required. Open and compare the original file before deciding.
        </p>
      )}

      {!isPending && (
        <p className="settled-decision-note">
          Decision recorded: <strong>{actualDecision}</strong>
          {sourceComparisonCompleted ? ' · source comparison completed' : ''}
        </p>
      )}

      {isPending && (
        <form
          onSubmit={(e) => {
            void submit(e);
          }}
          className="verify-form"
        >
          <label>
            Decision
            <select name="decision">
              <option value="verified">Verify</option>
              <option value="corrected">Correct</option>
              <option value="rejected">Reject</option>
            </select>
          </label>
          <label>
            Reason
            <input
              name="reason"
              maxLength={300}
              placeholder="Required for corrections or OCR confusable digits"
            />
          </label>
          <label>
            Corrected value
            <input name="corrected_value" placeholder="If correcting value" />
          </label>
          <label>
            Corrected unit
            <input name="corrected_unit" placeholder="If correcting unit (e.g., mg/dL)" />
          </label>
          <label>
            Confirmed value
            <input name="confirmed_value" placeholder="For OCR confirmation" />
          </label>
          <label>
            Confirmed unit
            <input name="confirmed_unit" placeholder="For OCR unit confirmation" />
          </label>
          <label className="check" style={{ gridColumn: '1 / -1', marginBottom: '12px' }}>
            <input type="checkbox" name="compared" /> I compared the original source image
          </label>
          <div style={{ gridColumn: '1 / -1' }}>
            <button disabled={busy}>
              {busy ? 'Recording…' : 'Record decision'}
            </button>
          </div>
          {error && (
            <div className="error" role="alert" style={{ gridColumn: '1 / -1' }}>
              {error}
            </div>
          )}
        </form>
      )}
    </div>
  );
}

function DocumentList({
  token,
  patientId,
  onOpen,
  selectedDocId,
  revision = 0,
}: {
  token: string;
  patientId?: string;
  onOpen?: (id: string, filename?: string) => void;
  selectedDocId?: string;
  revision?: number;
}) {
  const [items, setItems] = useState<DocumentMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setItems((await workflow.documents(token, patientId)).items);
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }, [token, patientId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load, revision]);

  return (
    <div className="card">
      <div className="card-title">
        <div>
          <div className="eyebrow">LABORATORY REPORTS</div>
          <h3>Patient documents</h3>
          <p>Documents are scoped by the server. Extracted facts require clinician review.</p>
        </div>
        <button
          type="button"
          className="secondary"
          onClick={() => void load()}
          disabled={loading}
        >
          Refresh
        </button>
      </div>
      {error && (
        <div className="error" role="alert">
          <span>{error}</span>
          <button type="button" className="secondary" onClick={() => void load()}>
            Retry
          </button>
        </div>
      )}
      {loading ? (
        <p>Loading documents…</p>
      ) : (
        !error &&
        (items.length ? (
          <div className="document-rows">
            {items.map((d) => (
              <div
                className={`patient-row ${selectedDocId === d.id ? 'patient-row--active' : ''}`}
                key={d.id}
              >
                <span className="patient-name">
                  <strong>{d.filename}</strong>
                  <small>
                    Uploaded {formatDateTime(d.uploaded_at)}
                    {d.page_count != null ? ` · ${d.page_count} page(s)` : ''}
                    {d.failure_code ? ` · failure: ${d.failure_code}` : ''}
                  </small>
                </span>
                <Status>{d.extraction_status}</Status>
                {onOpen && (
                  <button
                    type="button"
                    onClick={() => onOpen(d.id, d.filename)}
                  >
                    Review extraction →
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">No documents available.</div>
        ))
      )}
    </div>
  );
}

function DocumentReview({
  token,
  patient,
  revision,
  onVerified,
}: {
  token: string;
  patient: Patient;
  revision: number;
  onVerified: () => void;
}) {
  const [doc, setDoc] = useState('');
  const [docFilename, setDocFilename] = useState('');
  const [data, setData] = useState<Extraction | null>(null);
  const [text, setText] = useState<{
    source_truth_notice: string;
    pages: { page_index: number; text: string; extractor: string }[];
  } | null>(null);
  const [sourceOpened, setSourceOpened] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewMime, setPreviewMime] = useState<string>('');
  const [verificationsByFactId, setVerificationsByFactId] = useState<
    Record<string, FactVerificationEvidence>
  >({});
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const load = useCallback(
    async (value: string, filename?: string) => {
      setLoading(true);
      setError('');
      try {
        setDoc(value);
        if (filename) setDocFilename(filename);
        setData(await api.extraction(token, value));
      } catch (e) {
        setError(message(e));
      } finally {
        setLoading(false);
      }
    },
    [token],
  );

  async function source() {
    try {
      const blob = await api.file(token, doc);
      setSourceOpened(true);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.target = '_blank';
      a.rel = 'noopener';
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
      setError(message(e));
    }
  }

  async function toggleInlinePreview() {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      setPreviewUrl(null);
      setPreviewMime('');
      return;
    }
    try {
      const blob = await api.file(token, doc);
      setSourceOpened(true);
      setPreviewMime(blob.type || '');
      setPreviewUrl(URL.createObjectURL(blob));
    } catch (e) {
      setError(message(e));
    }
  }

  async function readText() {
    try {
      setText(await api.text(token, doc));
    } catch (e) {
      setError(message(e));
    }
  }

  const pendingCount = data?.facts.filter((f) => f.verification_status === 'pending').length ?? 0;
  const verifiedCount =
    data?.facts.filter((f) => f.verification_status === 'verified').length ?? 0;

  return (
    <>
      <DocumentList
        token={token}
        patientId={patient.id}
        selectedDocId={doc}
        revision={revision}
        onOpen={(id, fname) => {
          setText(null);
          setSourceOpened(false);
          if (previewUrl) {
            URL.revokeObjectURL(previewUrl);
            setPreviewUrl(null);
            setPreviewMime('');
          }
          setVerificationsByFactId({});
          void load(id, fname);
        }}
      />
      {loading && <div className="card empty">Loading extraction…</div>}
      {error && (
        <div className="error" role="alert">
          <span>{error}</span>
          {doc && (
            <button type="button" className="secondary" onClick={() => void load(doc)}>
              Retry
            </button>
          )}
        </div>
      )}
      {data && (
        <div className="card">
          <div className="card-title">
            <div>
              <div className="eyebrow">DOCUMENT REVIEW</div>
              <h3>Extracted facts {docFilename ? `· ${docFilename}` : ''}</h3>
              <p>
                {verifiedCount} verified · {pendingCount} pending review · Document status:{' '}
                <strong>{data.document_status.replaceAll('_', ' ')}</strong>
              </p>
            </div>
            <Status>{data.document_status}</Status>
          </div>

          <div className="actions">
            <button type="button" className="secondary" onClick={() => void source()}>
              Open original source ↗
            </button>
            <button type="button" className="secondary" onClick={() => void toggleInlinePreview()}>
              {previewUrl ? 'Hide inline preview' : 'Preview source inline'}
            </button>
            <button type="button" className="secondary" onClick={() => void readText()}>
              View extracted text
            </button>
            {sourceOpened && (
              <span className="status status--ok">Original source opened in session</span>
            )}
          </div>

          {previewUrl && (
            <div className="source-preview-box">
              <div className="source-preview-box__head">
                <span>Original source preview {docFilename ? `· ${docFilename}` : ''}</span>
                <button
                  type="button"
                  className="text-button"
                  onClick={() => {
                    URL.revokeObjectURL(previewUrl);
                    setPreviewUrl(null);
                    setPreviewMime('');
                  }}
                >
                  Close preview
                </button>
              </div>
              {previewMime.startsWith('image/') ? (
                <img src={previewUrl} alt={docFilename || 'Original laboratory report'} />
              ) : (
                <iframe src={previewUrl} title={docFilename || 'Original laboratory document'} />
              )}
            </div>
          )}

          <p className="subtle">
            Extracted text is engine output, not source truth. Compare against the original
            document before verifying measurements.
          </p>

          <details className="tech-details">
            <summary>Technical details (document identifier &amp; extraction metadata)</summary>
            <p>
              Document ID: <code>{data.document_id}</code>
            </p>
          </details>

          {data.failure_code && (
            <div className="warning">Extraction failure: {data.failure_code}</div>
          )}
          {data.verification_issues.map((i) => (
            <div className="warning" key={i.issue_id}>
              <strong>{i.issue_type}</strong> · {i.message}
            </div>
          ))}
          {!data.facts.length && <div className="empty">No extracted facts available.</div>}
          {data.facts.map((f) => (
            <FactReview
              key={f.fact_id}
              fact={f}
              token={token}
              documentId={doc}
              refresh={() => load(doc)}
              onVerified={onVerified}
              verificationEvidence={verificationsByFactId[f.fact_id]}
              onDecisionRecorded={(factId, v) => {
                if (v) {
                  setVerificationsByFactId((prev) => ({ ...prev, [factId]: v }));
                }
              }}
            />
          ))}
          {text && (
            <div className="evidence">
              <strong>{text.source_truth_notice}</strong>
              {text.pages.length ? (
                text.pages.map((p) => (
                  <div key={p.page_index}>
                    <h4>
                      Page {p.page_index + 1} · {p.extractor}
                    </h4>
                    <pre>{p.text}</pre>
                  </div>
                ))
              ) : (
                <p>Extracted text unavailable.</p>
              )}
            </div>
          )}
        </div>
      )}
    </>
  );
}

function CheckIn({
  token,
  onSaved,
}: {
  token: string;
  onSaved: () => void;
}) {
  const [kind, setKind] = useState('systolic_bp');
  const [result, setResult] = useState('');
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const unit = kind === 'glucose' ? 'mg/dL' : kind === 'heart_rate' ? 'bpm' : 'mmHg';

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (lock.current) return;
    const form = e.currentTarget;
    const d = new FormData(form);
    const when = new Date(field(d, 'measured_at'));
    if (Number.isNaN(when.getTime())) {
      setResult('Provide a valid measurement date and time.');
      return;
    }
    lock.current = true;
    setBusy(true);
    try {
      const saved = await api.checkin(token, {
        measured_at: when.toISOString(),
        measure_type: kind,
        value: Number(field(d, 'value')),
        unit,
        note: field(d, 'note').trim() || null,
      });
      setResult(
        `Saved ${formatMeasureName(saved.measure_type)} (${saved.value} ${saved.unit}) · ${formatTrustLabel(saved.trust_level)}`,
      );
      form.reset();
      onSaved();
    } catch (e) {
      setResult(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="card">
      <div className="card-title">
        <div>
          <div className="eyebrow">SELF-REPORTED MEASUREMENT</div>
          <h3>Submit a check-in</h3>
          <p>
            Entries are saved as self-reported measurements (format-checked, not doctor-verified).
          </p>
        </div>
      </div>
      <form
        onSubmit={(e) => {
          void submit(e);
        }}
      >
        <div className="form-grid">
          <label>
            Measurement type
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="systolic_bp">Systolic blood pressure (mmHg)</option>
              <option value="diastolic_bp">Diastolic blood pressure (mmHg)</option>
              <option value="heart_rate">Heart rate (bpm)</option>
              <option value="glucose">Blood glucose (mg/dL)</option>
            </select>
          </label>
          <label>
            Value ({unit})
            <input name="value" type="number" step="0.01" required />
          </label>
          <label>
            Measured at
            <input name="measured_at" type="datetime-local" required />
          </label>
          <label>
            Note (optional)
            <input name="note" maxLength={500} placeholder="Optional context for your care team" />
          </label>
        </div>
        <button disabled={busy}>{busy ? 'Saving…' : 'Submit check-in'} →</button>
      </form>
      {result && (
        <p role="status" className="feedback">
          {result}
        </p>
      )}
    </div>
  );
}

function PatientList({
  patients,
  selectedId,
  docCounts,
  docCountsStatus,
  enableSearch = false,
  hasMore = false,
  choose,
}: {
  patients: Patient[];
  selectedId?: string | undefined;
  docCounts: Record<string, number>;
  docCountsStatus: 'loading' | 'ready' | 'unavailable';
  enableSearch?: boolean;
  hasMore?: boolean;
  choose: (p: Patient) => void;
}) {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return patients;
    return patients.filter(
      (p) =>
        p.display_name.toLowerCase().includes(q) ||
        formatDisplayName(p.display_name).toLowerCase().includes(q) ||
        p.external_ref.toLowerCase().includes(q),
    );
  }, [patients, query]);

  return (
    <div className="card patient-list">
      {enableSearch && (
        <div className="patient-directory-toolbar">
          <label className="patient-search-box">
            <span className="sr-only">Search loaded patients</span>
            <NavIcon name="search" />
            <input
              type="search"
              aria-label="Search loaded patients"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter loaded patients by name or reference…"
            />
          </label>
          <span className="directory-scope-note">
            Showing {filtered.length} of {patients.length} loaded record(s)
            {hasMore ? ' · Paginated list (load more below)' : ''}
          </span>
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="empty">
          {patients.length === 0
            ? 'No assigned patients available.'
            : 'No loaded patient records match your filter.'}
        </div>
      ) : (
        filtered.map((p) => {
          const cleanName = formatDisplayName(p.display_name);
          const authDocCount = docCounts[p.id];
          const docLabel =
            docCountsStatus === 'ready' && typeof authDocCount === 'number'
              ? `${authDocCount} document${authDocCount === 1 ? '' : 's'}`
              : docCountsStatus === 'loading'
                ? 'loading documents…'
                : 'documents via review tab';
          return (
            <button
              className={`patient-row ${selectedId === p.id ? 'patient-row--active' : ''}`}
              key={p.id}
              onClick={() => choose(p)}
            >
              <span className="patient-avatar">{cleanName.charAt(0)}</span>
              <span className="patient-name">
                <strong>{cleanName}</strong>
                <small>
                  <span className="ref-badge">{p.external_ref}</span> · Patient record
                </small>
              </span>
              <span className="patient-count">
                <strong>{p.observation_count}</strong> observations · {docLabel}
              </span>
              <span className="row-arrow">Open record →</span>
            </button>
          );
        })
      )}
    </div>
  );
}

function PatientContextBar({
  patients,
  selected,
  patientCursor,
  morePatientsBusy = false,
  selectedDocCount,
  onSelect,
  onMorePatients,
}: {
  patients: Patient[];
  selected: Patient | null;
  patientCursor: string | null;
  morePatientsBusy?: boolean | undefined;
  selectedDocCount?: number | null | undefined;
  onSelect: (p: Patient | null) => void;
  onMorePatients: () => void;
}) {
  return (
    <div className="card selection patient-context-bar">
      <div className="patient-context-bar__selector">
        <label>
          Selected patient
          <select
            value={selected?.id || ''}
            onChange={(e) =>
              onSelect(patients.find((p) => p.id === e.target.value) || null)
            }
          >
            <option value="">Select an assigned patient</option>
            {patients.map((p) => (
              <option value={p.id} key={p.id}>
                {formatDisplayName(p.display_name)} · {p.external_ref}
              </option>
            ))}
          </select>
        </label>
        {patientCursor && (
          <button
            type="button"
            className="secondary"
            disabled={morePatientsBusy}
            onClick={onMorePatients}
          >
            {morePatientsBusy ? 'Loading…' : 'Load more patients'}
          </button>
        )}
      </div>

      {selected && (
        <div className="patient-context-bar__details">
          <div className="patient-context-badges">
            <span className="status status--ok">{selected.external_ref}</span>
            <span className="status status--neutral">
              {selected.observation_count} observation(s)
            </span>
            {typeof selectedDocCount === 'number' && (
              <span className="status status--neutral">
                {selectedDocCount} document(s)
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

const MAX_DOC_COUNT_PATIENTS = 10;

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [expired, setExpired] = useState(false);
  const [section, setSection] = useState<Section>('overview');
  const [patients, setPatients] = useState<Patient[]>([]);
  const [patientsLoading, setPatientsLoading] = useState(true);
  const [patientsError, setPatientsError] = useState('');
  const [patientCursor, setPatientCursor] = useState<string | null>(null);
  const [docCountsByPatientId, setDocCountsByPatientId] = useState<Record<string, number>>({});
  const [docsByPatientId, setDocsByPatientId] = useState<Record<string, DocumentMeta[]>>({});
  const [docCountsStatus, setDocCountsStatus] = useState<'loading' | 'ready' | 'unavailable'>(
    'loading',
  );
  const [overviewTasks, setOverviewTasks] = useState<Task[]>([]);
  const [overviewTasksStatus, setOverviewTasksStatus] = useState<
    'loading' | 'ready' | 'unavailable'
  >('loading');
  const [patientDocsCount, setPatientDocsCount] = useState<number | null>(null);
  const [selected, setSelected] = useState<Patient | null>(null);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [observations, setObservations] = useState<Observation[]>([]);
  const [obsCursor, setObsCursor] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [morePatientsBusy, setMorePatientsBusy] = useState(false);
  const [moreObsBusy, setMoreObsBusy] = useState(false);
  const [revision, setRevision] = useState(0);

  const token = session?.access_token;
  const role = session?.user.role;
  const selectedPatientId = selected?.id ?? null;

  const tokenRef = useRef<string | undefined>(token);
  const roleRef = useRef<Session['user']['role'] | undefined>(role);
  const selectedPatientIdRef = useRef<string | null>(selectedPatientId);
  const revisionRef = useRef<number>(revision);
  const patientsEpochRef = useRef(0);
  const obsEpochRef = useRef(0);
  const morePatientsLockRef = useRef(false);
  const moreObsLockRef = useRef(false);

  useEffect(() => {
    tokenRef.current = token;
    roleRef.current = role;
    selectedPatientIdRef.current = selectedPatientId;
    revisionRef.current = revision;
  }, [token, role, selectedPatientId, revision]);

  const invalidatePagination = useCallback(() => {
    patientsEpochRef.current += 1;
    obsEpochRef.current += 1;
    morePatientsLockRef.current = false;
    moreObsLockRef.current = false;
    setMorePatientsBusy(false);
    setMoreObsBusy(false);
  }, []);

  const selectPatient = useCallback((next: Patient | null) => {
    selectedPatientIdRef.current = next?.id ?? null;
    patientsEpochRef.current += 1;
    obsEpochRef.current += 1;
    morePatientsLockRef.current = false;
    moreObsLockRef.current = false;
    setMorePatientsBusy(false);
    setMoreObsBusy(false);
    setSelected(next);
  }, []);

  useEffect(() => {
    const handle = () => {
      tokenRef.current = undefined;
      roleRef.current = undefined;
      selectedPatientIdRef.current = null;
      invalidatePagination();
      setSession(null);
      setSelected(null);
      setPatients([]);
      setPatientCursor(null);
      setDocCountsByPatientId({});
      setDocsByPatientId({});
      setDocCountsStatus('loading');
      setOverviewTasks([]);
      setOverviewTasksStatus('loading');
      setPatientDocsCount(null);
      setPatientsLoading(true);
      setPatientsError('');
      setObservations([]);
      setObsCursor(null);
      setTimeline(null);
      setExpired(true);
    };
    window.addEventListener('demo-session-expired', handle);
    return () => window.removeEventListener('demo-session-expired', handle);
  }, [invalidatePagination]);

  // P1-A: Re-fetch assigned patients on login AND whenever `revision` increments
  // (e.g., after document verification promotes a new observation), updating both
  // `patients` and the active `selected` patient counts without losing selection.
  useEffect(() => {
    patientsEpochRef.current += 1;
    morePatientsLockRef.current = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMorePatientsBusy(false);
    if (!token || role !== 'doctor') return;
    let active = true;
    const reqEpoch = patientsEpochRef.current;
    setPatientsLoading(true);
    setPatientsError('');
    api
      .patients(token)
      .then((p) => {
        if (!active || patientsEpochRef.current !== reqEpoch) return;
        setPatients(p.items);
        setPatientCursor(p.next_cursor);
        setPatientsLoading(false);
        setSelected((prev) =>
          prev ? (p.items.find((item) => item.id === prev.id) ?? prev) : null,
        );
      })
      .catch((e) => {
        if (active && patientsEpochRef.current === reqEpoch) {
          setPatientsError(message(e));
          setPatientsLoading(false);
        }
      });
    return () => {
      active = false;
      patientsEpochRef.current += 1;
    };
  }, [token, role, revision]);

  // Section 8 Discrepancy Resolution:
  // `GET /api/v1/doctor/patients` returns a Phase-2 hardcoded placeholder `document_count = 0`
  // on PatientRead (`backend/app/services/patients.py:132`). To display accurate document counts
  // without inventing numbers or showing a false 0 when unavailable, query the authoritative
  // doctor-scoped endpoint `GET /api/v1/demo/workflow/documents?patient_id={id}` for loaded patients.
  useEffect(() => {
    if (!token || role !== 'doctor') return;
    if (patientsLoading) return;
    if (patients.length === 0) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setDocCountsByPatientId({});
      setDocsByPatientId({});
      setDocCountsStatus('ready');
      return;
    }
    let active = true;
    const boundedPatients = patients.slice(0, MAX_DOC_COUNT_PATIENTS);
    setDocCountsStatus('loading');

    Promise.all(
      boundedPatients.map(async (p) => {
        const res = await workflow.documents(token, p.id);
        if (!res || !Array.isArray(res.items)) {
          throw new Error('Document list unavailable');
        }
        return [p.id, res.items] as const;
      }),
    )
      .then((entries) => {
        if (!active) return;
        const countMap: Record<string, number> = {};
        const docsMap: Record<string, DocumentMeta[]> = {};
        for (const [id, list] of entries) {
          countMap[id] = list.length;
          docsMap[id] = list;
        }
        setDocCountsByPatientId(countMap);
        setDocsByPatientId(docsMap);
        setDocCountsStatus('ready');
      })
      .catch(() => {
        if (!active) return;
        setDocCountsByPatientId({});
        setDocsByPatientId({});
        setDocCountsStatus('unavailable');
      });

    return () => {
      active = false;
    };
  }, [token, role, patients, patientsLoading, revision]);

  // Dashboard task and patient-document summaries (real API only, graceful fallback if workflow disabled)
  useEffect(() => {
    if (!token || (role !== 'doctor' && role !== 'patient')) return;
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setOverviewTasksStatus('loading');
    const tasksPromise = workflow
      .tasks(token)
      .then((res) => (res && Array.isArray(res.items) ? res.items : null))
      .catch(() => null);
    const docsPromise =
      role === 'patient'
        ? workflow
            .documents(token)
            .then((res) => (res && Array.isArray(res.items) ? res.items.length : null))
            .catch(() => null)
        : Promise.resolve(null);

    void Promise.all([tasksPromise, docsPromise]).then(([tasksList, patDocs]) => {
      if (!active) return;
      if (tasksList) {
        setOverviewTasks(tasksList);
        setOverviewTasksStatus('ready');
      } else {
        setOverviewTasks([]);
        setOverviewTasksStatus('unavailable');
      }
      setPatientDocsCount(patDocs);
    });

    return () => {
      active = false;
    };
  }, [token, role, revision]);

  // P1-A: Clear scoped data immediately when identity or patient ID changes, and
  // re-fetch timeline + observations whenever `revision` increments (such as after
  // fact verification in DocumentReview). `active` flag prevents stale responses
  // from a previously selected patient from overwriting the current patient.
  useEffect(() => {
    obsEpochRef.current += 1;
    moreObsLockRef.current = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMoreObsBusy(false);
    if (!token || !role) return;
    let active = true;
    const reqEpoch = obsEpochRef.current;
    setError('');
    setObservations([]);
    setTimeline(null);
    setObsCursor(null);
    if (role === 'doctor' && !selectedPatientId) return;
    if (role !== 'doctor' && role !== 'patient') return;
    setLoading(true);
    const targetPatientId = selectedPatientId;
    const calls =
      role === 'doctor' && targetPatientId
        ? Promise.all([
            api.timeline(token, targetPatientId),
            api.observations(token, targetPatientId),
          ])
        : Promise.all([Promise.resolve(null), api.checkins(token)]);

    calls
      .then(([t, p]) => {
        if (!active || obsEpochRef.current !== reqEpoch) return;
        if (role === 'doctor' && t && t.patient_id !== targetPatientId) return;
        setTimeline(t);
        setObservations(p.items);
        setObsCursor(p.next_cursor);
      })
      .catch((e) => {
        if (active && obsEpochRef.current === reqEpoch) setError(message(e));
      })
      .finally(() => {
        if (active && obsEpochRef.current === reqEpoch) setLoading(false);
      });
    return () => {
      active = false;
      obsEpochRef.current += 1;
    };
  }, [token, role, selectedPatientId, revision]);

  const triggerRefresh = useCallback(() => {
    revisionRef.current += 1;
    invalidatePagination();
    setRevision((v) => v + 1);
  }, [invalidatePagination]);

  async function morePatients() {
    if (
      !token ||
      role !== 'doctor' ||
      !patientCursor ||
      patientsLoading ||
      morePatientsLockRef.current
    ) {
      return;
    }
    const reqEpoch = patientsEpochRef.current;
    const reqToken = token;
    const reqRole = role;
    const reqPatientId = selectedPatientId;
    const reqRevision = revision;
    const reqCursor = patientCursor;
    morePatientsLockRef.current = true;
    setMorePatientsBusy(true);
    try {
      const p = await api.patients(reqToken, reqCursor);
      if (
        patientsEpochRef.current !== reqEpoch ||
        tokenRef.current !== reqToken ||
        roleRef.current !== reqRole ||
        selectedPatientIdRef.current !== reqPatientId ||
        revisionRef.current !== reqRevision
      ) {
        return;
      }
      setPatients((v) => {
        const seen = new Set(v.map((item) => item.id));
        return [...v, ...p.items.filter((item) => !seen.has(item.id))];
      });
      setPatientCursor(p.next_cursor);
    } catch (e) {
      if (
        patientsEpochRef.current === reqEpoch &&
        tokenRef.current === reqToken &&
        roleRef.current === reqRole &&
        selectedPatientIdRef.current === reqPatientId &&
        revisionRef.current === reqRevision
      ) {
        setError(message(e));
      }
    } finally {
      if (patientsEpochRef.current === reqEpoch) {
        morePatientsLockRef.current = false;
        setMorePatientsBusy(false);
      }
    }
  }

  async function moreObs() {
    if (
      !token ||
      !role ||
      !obsCursor ||
      loading ||
      moreObsLockRef.current ||
      (role === 'doctor' && !selectedPatientId)
    ) {
      return;
    }
    const reqEpoch = obsEpochRef.current;
    const reqToken = token;
    const reqRole = role;
    const reqPatientId = selectedPatientId;
    const reqRevision = revision;
    const reqCursor = obsCursor;
    moreObsLockRef.current = true;
    setMoreObsBusy(true);
    try {
      const p =
        reqRole === 'doctor' && reqPatientId
          ? await api.observations(reqToken, reqPatientId, reqCursor)
          : await api.checkins(reqToken, reqCursor);
      if (
        obsEpochRef.current !== reqEpoch ||
        tokenRef.current !== reqToken ||
        roleRef.current !== reqRole ||
        selectedPatientIdRef.current !== reqPatientId ||
        revisionRef.current !== reqRevision
      ) {
        return;
      }
      setObservations((v) => {
        const seen = new Set(v.map((item) => item.id));
        return [...v, ...p.items.filter((item) => !seen.has(item.id))];
      });
      setObsCursor(p.next_cursor);
    } catch (e) {
      if (
        obsEpochRef.current === reqEpoch &&
        tokenRef.current === reqToken &&
        roleRef.current === reqRole &&
        selectedPatientIdRef.current === reqPatientId &&
        revisionRef.current === reqRevision
      ) {
        setError(message(e));
      }
    } finally {
      if (obsEpochRef.current === reqEpoch) {
        moreObsLockRef.current = false;
        setMoreObsBusy(false);
      }
    }
  }

  if (!session) {
    return (
      <Login
        expired={expired}
        onLogin={(s) => {
          tokenRef.current = s.access_token;
          roleRef.current = s.user.role;
          selectedPatientIdRef.current = null;
          invalidatePagination();
          setSelected(null);
          setPatients([]);
          setPatientCursor(null);
          setDocCountsByPatientId({});
          setDocsByPatientId({});
          setDocCountsStatus('loading');
          setOverviewTasks([]);
          setOverviewTasksStatus('loading');
          setPatientDocsCount(null);
          setObservations([]);
          setObsCursor(null);
          setTimeline(null);
          setSession(s);
          setExpired(false);
          setSection('overview');
          setError('');
        }}
      />
    );
  }

  const nav: Section[] =
    role === 'doctor'
      ? ['overview', 'patients', 'timeline', 'documents', 'workflow', 'tasks']
      : role === 'patient'
        ? ['overview', 'checkin', 'documents', 'tasks']
        : ['overview'];

  const date = new Intl.DateTimeFormat(undefined, {
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  }).format(new Date());

  const userDisplayName = formatDisplayName(session.user.display_name);
  const selectedDisplayName = selected ? formatDisplayName(selected.display_name) : '';
  const totalAuthoritativeDocs = Object.values(docCountsByPatientId).reduce(
    (acc, n) => acc + n,
    0,
  );
  const selectedDocCount = selected
    ? docCountsStatus === 'ready'
      ? (docCountsByPatientId[selected.id] ?? null)
      : null
    : null;
  const pendingReviewDocs = Object.entries(docsByPatientId).flatMap(([pid, list]) => {
    const owner = patients.find((p) => p.id === pid);
    return list
      .filter((doc) => doc.extraction_status !== 'verified')
      .map((doc) => ({ doc, patient: owner }));
  });
  const openOverviewTasks = overviewTasks.filter((t) => t.status === 'open');

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand />
        <div className="nav-label">
          {role === 'doctor' ? 'CLINICIAN WORKSPACE' : 'PATIENT PORTAL'}
        </div>
        <nav aria-label="Main navigation">
          {nav.map((n) => (
            <button
              key={n}
              className={section === n ? 'nav-item active' : 'nav-item'}
              onClick={() => {
                setSection(n);
                setError('');
              }}
            >
              <span className="nav-icon-wrap">
                <NavIcon name={n} />
              </span>
              {labels[n]}
            </button>
          ))}
        </nav>

        {role === 'doctor' && selected && (
          <div className="sidebar-patient-pill">
            <small>ACTIVE PATIENT</small>
            <strong>{selectedDisplayName}</strong>
            <span>{selected.external_ref}</span>
            <div className="sidebar-patient-links">
              <button
                type="button"
                className="sidebar-quick-btn"
                onClick={() => {
                  setSection('timeline');
                  setError('');
                }}
              >
                Timeline
              </button>
              <button
                type="button"
                className="sidebar-quick-btn"
                onClick={() => {
                  setSection('documents');
                  setError('');
                }}
              >
                Docs
              </button>
              <button
                type="button"
                className="sidebar-quick-btn"
                onClick={() => {
                  setSection('workflow');
                  setError('');
                }}
              >
                Workflow
              </button>
            </div>
          </div>
        )}

        <div className="sidebar-bottom">
          <div className="profile">
            <div className="avatar">{userDisplayName.charAt(0)}</div>
            <div className="profile-meta">
              <strong>{userDisplayName}</strong>
              <small>{role === 'doctor' ? 'Clinician' : role} account</small>
            </div>
            <button
              className="logout"
              onClick={() => {
                void (async () => {
                  invalidatePagination();
                  try {
                    await api.logout(session.access_token);
                    tokenRef.current = undefined;
                    roleRef.current = undefined;
                    selectedPatientIdRef.current = null;
                    invalidatePagination();
                    setSession(null);
                    setSelected(null);
                    setPatients([]);
                    setPatientCursor(null);
                    setDocCountsByPatientId({});
                    setDocsByPatientId({});
                    setDocCountsStatus('loading');
                    setOverviewTasks([]);
                    setOverviewTasksStatus('loading');
                    setPatientDocsCount(null);
                    setPatientsLoading(true);
                    setPatientsError('');
                    setObservations([]);
                    setObsCursor(null);
                    setTimeline(null);
                  } catch (e) {
                    setError(message(e));
                  }
                })();
              }}
              aria-label="Sign out"
              title="Sign out"
            >
              <NavIcon name="logout" />
            </button>
          </div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div className="topbar-breadcrumbs">
            <span className="topbar-workspace-badge">
              <span className="topbar-live-dot" aria-hidden="true" />
              {role === 'doctor' ? 'Clinician Workspace' : 'Patient Portal'}
            </span>
            <span className="slash" aria-hidden="true">
              <NavIcon name="chevron" />
            </span>
            <strong className="topbar-section-title">{labels[section]}</strong>
            {role === 'doctor' && selected && (
              <>
                <span className="slash" aria-hidden="true">
                  <NavIcon name="chevron" />
                </span>
                <span className="topbar-patient-tag">
                  <span className="topbar-patient-dot" aria-hidden="true">
                    {selectedDisplayName.charAt(0)}
                  </span>
                  {selectedDisplayName} · {selected.external_ref}
                </span>
              </>
            )}
          </div>
          <div className="top-right">
            <span className="scope-disclosure-pill" role="note">
              <NavIcon name="shield" />
              <span>Academic prototype • Synthetic data • Not for clinical use</span>
            </span>
            <span className="top-date">
              <NavIcon name="calendar" />
              <span>{date}</span>
            </span>
          </div>
        </header>

        <div className="content">
          <div className="page-heading">
            <div>
              <div className="eyebrow">
                {role === 'doctor'
                  ? 'CARE COORDINATION & FOLLOW-UP WORKSPACE'
                  : role === 'patient'
                    ? 'PATIENT FOLLOW-UP PORTAL'
                    : 'WORKSPACE'}
              </div>
              <h1>
                {section === 'overview'
                  ? `Welcome back, ${userDisplayName}`
                  : labels[section]}
              </h1>
              <p>
                {section === 'overview'
                  ? role === 'doctor'
                    ? 'Monitor assigned patient records, review laboratory documents, and finalize grounded follow-up summaries.'
                    : 'Review your recorded measurements, submit home check-ins, and view clinician-approved follow-up summaries.'
                  : section === 'patients'
                    ? 'Select an assigned patient record to inspect longitudinal measurements, laboratory documents, and AI follow-up runs.'
                    : section === 'timeline'
                      ? 'Explore recorded measurements and their provenance over time without clinical interpretation.'
                      : section === 'documents'
                        ? 'Upload laboratory reports or review extracted document facts against original source files.'
                        : section === 'checkin'
                          ? 'Record a self-reported measurement for your longitudinal health record.'
                          : section === 'workflow'
                            ? 'Execute the evidence-bound AI follow-up workflow with mandatory clinician review and approval.'
                            : 'Review in-app follow-up tasks and clinician-approved summaries.'}
              </p>
            </div>
            {role === 'doctor' && section === 'overview' && (
              <div className="actions">
                <button type="button" onClick={() => setSection('patients')}>
                  Patient directory →
                </button>
                {selected && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setSection('workflow')}
                  >
                    Open {selectedDisplayName} AI Follow-up
                  </button>
                )}
              </div>
            )}
          </div>

          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}

          {role === 'demo_admin' && (
            <div className="card empty">
              This interface supports doctor and patient accounts. Backend authorization remains
              authoritative.
            </div>
          )}

          {role === 'doctor' && section === 'overview' && (
            <>
              <div className="stats stats--four">
                <div className="stat">
                  <div className="stat-top">
                    <small>ASSIGNED PATIENTS</small>
                    <span className="icon-box">
                      <NavIcon name="patients" />
                    </span>
                  </div>
                  <strong>
                    {patientsLoading
                      ? '…'
                      : patientsError
                        ? '—'
                        : patientCursor
                          ? `${patients.length}+`
                          : patients.length}
                  </strong>
                  <p>Active patient records in your scope</p>
                </div>
                <div className="stat">
                  <div className="stat-top">
                    <small>RECORDED OBSERVATIONS</small>
                    <span className="icon-box teal">
                      <NavIcon name="timeline" />
                    </span>
                  </div>
                  <strong>
                    {patientsLoading
                      ? '…'
                      : patientsError
                        ? '—'
                        : patients.reduce((acc, p) => acc + p.observation_count, 0)}
                  </strong>
                  <p>Across loaded assigned patients</p>
                </div>
                <div className="stat">
                  <div className="stat-top">
                    <small>UPLOADED DOCUMENTS</small>
                    <span className="icon-box amber">
                      <NavIcon name="documents" />
                    </span>
                  </div>
                  <strong data-testid="kpi-uploaded-documents">
                    {patientsLoading || docCountsStatus === 'loading'
                      ? '…'
                      : patientsError || docCountsStatus === 'unavailable'
                        ? 'Unavailable'
                        : totalAuthoritativeDocs}
                  </strong>
                  <p>
                    {docCountsStatus === 'unavailable'
                      ? 'Document count endpoint unavailable'
                      : pendingReviewDocs.length > 0
                        ? `${pendingReviewDocs.length} awaiting clinician review`
                        : patients.length > MAX_DOC_COUNT_PATIENTS
                          ? `Across first ${MAX_DOC_COUNT_PATIENTS} loaded patients`
                          : 'Authoritative count across loaded patients'}
                  </p>
                </div>
                <div className="stat">
                  <div className="stat-top">
                    <small>OPEN FOLLOW-UP TASKS</small>
                    <span className="icon-box">
                      <NavIcon name="tasks" />
                    </span>
                  </div>
                  <strong>
                    {overviewTasksStatus === 'loading'
                      ? '…'
                      : overviewTasksStatus === 'unavailable'
                        ? '—'
                        : openOverviewTasks.length}
                  </strong>
                  <p>
                    {overviewTasksStatus === 'unavailable'
                      ? 'Workflow task summary unavailable'
                      : `${overviewTasks.length} total task(s) recorded`}
                  </p>
                </div>
              </div>

              {!patientsLoading && !patientsError && patients.length > 0 && (
                <div className="guidance-banner">
                  <div>
                    <strong>
                      {selected
                        ? `Active record: ${selectedDisplayName} (${selected.external_ref})`
                        : 'Select an assigned patient to begin review'}
                    </strong>
                    <p>
                      {selected
                        ? 'Inspect longitudinal trends, verify uploaded reports against original files, or launch a grounded follow-up run.'
                        : 'Choose any patient below to view measurements, laboratory verification status, and follow-up tasks.'}
                    </p>
                  </div>
                  {selected && (
                    <div className="actions">
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => setSection('timeline')}
                      >
                        View timeline
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => setSection('documents')}
                      >
                        Review docs
                      </button>
                    </div>
                  )}
                </div>
              )}

              {!patientsLoading && !patientsError && patients.length > 0 && (
                <DashboardCharts
                  patients={patients}
                  docsByPatientId={docsByPatientId}
                  docCountsStatus={docCountsStatus}
                  tasks={overviewTasks}
                  tasksStatus={overviewTasksStatus}
                  onSelectPatient={(p) => {
                    selectPatient(p);
                    setSection('timeline');
                  }}
                />
              )}

              <div className="dashboard-grid">
                <section aria-label="Assigned patient overview">
                  <div className="section-heading">
                    <div>
                      <h2>Assigned patient records</h2>
                      <p>Select a patient to inspect their measurement timeline, documents, or AI follow-up.</p>
                    </div>
                    <button className="text-button" onClick={() => setSection('patients')}>
                      Full patient directory →
                    </button>
                  </div>
                  {patientsLoading ? (
                    <div className="card empty">Loading patients…</div>
                  ) : patientsError ? (
                    <div className="error" role="alert">
                      {patientsError}
                    </div>
                  ) : (
                    <PatientList
                      patients={patients.slice(0, 6)}
                      selectedId={selected?.id}
                      docCounts={docCountsByPatientId}
                      docCountsStatus={docCountsStatus}
                      choose={(p) => {
                        selectPatient(p);
                        setSection('timeline');
                      }}
                    />
                  )}
                </section>

                <aside className="dashboard-side" aria-label="Clinician review queues">
                  <div className="card dashboard-queue-card">
                    <div className="card-title">
                      <div>
                        <div className="eyebrow">DOCUMENT QUEUE</div>
                        <h3>Documents needing review</h3>
                      </div>
                      <span
                        className={`status ${
                          pendingReviewDocs.length > 0 ? 'status--warn' : 'status--ok'
                        }`}
                      >
                        {docCountsStatus === 'ready'
                          ? `${pendingReviewDocs.length} pending`
                          : docCountsStatus}
                      </span>
                    </div>
                    {docCountsStatus === 'loading' ? (
                      <p className="subtle">Checking patient documents…</p>
                    ) : docCountsStatus === 'unavailable' ? (
                      <p className="subtle">Document review queue unavailable.</p>
                    ) : pendingReviewDocs.length === 0 ? (
                      <div className="empty-inline">
                        <p>All loaded documents verified</p>
                        <small>No pending OCR or extraction verifications found.</small>
                      </div>
                    ) : (
                      <div className="queue-list">
                        {pendingReviewDocs.slice(0, 5).map(({ doc, patient: owner }) => (
                          <div className="queue-item" key={doc.id}>
                            <div className="queue-item__meta">
                              <strong>{doc.filename}</strong>
                              <small>
                                {owner ? formatDisplayName(owner.display_name) : 'Assigned patient'} ·{' '}
                                {doc.extraction_status.replaceAll('_', ' ')}
                              </small>
                            </div>
                            {owner && (
                              <button
                                type="button"
                                className="secondary queue-item__btn"
                                onClick={() => {
                                  selectPatient(owner);
                                  setSection('documents');
                                }}
                              >
                                Inspect →
                              </button>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="card dashboard-queue-card">
                    <div className="card-title">
                      <div>
                        <div className="eyebrow">FOLLOW-UP QUEUE</div>
                        <h3>Active in-app tasks</h3>
                      </div>
                      <span className="status status--neutral">
                        {overviewTasksStatus === 'ready'
                          ? `${openOverviewTasks.length} open`
                          : overviewTasksStatus}
                      </span>
                    </div>
                    {overviewTasksStatus === 'loading' ? (
                      <p className="subtle">Loading follow-up tasks…</p>
                    ) : overviewTasksStatus === 'unavailable' ? (
                      <p className="subtle">Follow-up tasks are unavailable when workflow API is off.</p>
                    ) : openOverviewTasks.length === 0 ? (
                      <div className="empty-inline">
                        <p>No open follow-up tasks</p>
                        <small>Tasks appear here after clinician approval of a grounded draft.</small>
                      </div>
                    ) : (
                      <div className="queue-list">
                        {openOverviewTasks.slice(0, 4).map((t) => {
                          const owner = patients.find((p) => p.id === t.patient_id);
                          return (
                            <div className="queue-item" key={t.task_id}>
                              <div className="queue-item__meta">
                                <strong>{t.title}</strong>
                                <small>
                                  {owner ? `${formatDisplayName(owner.display_name)} · ` : ''}
                                  {t.due_date ? `Due ${t.due_date}` : 'No due date'}
                                </small>
                              </div>
                              {owner && (
                                <button
                                  type="button"
                                  className="secondary queue-item__btn"
                                  onClick={() => {
                                    selectPatient(owner);
                                    setSection('tasks');
                                  }}
                                >
                                  Open →
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </aside>
              </div>
            </>
          )}

          {role === 'doctor' && section === 'patients' && (
            <>
              {patientsLoading ? (
                <div className="card empty">Loading patients…</div>
              ) : patientsError ? (
                <div className="error" role="alert">
                  {patientsError}
                </div>
              ) : (
                <PatientList
                  patients={patients}
                  selectedId={selected?.id}
                  docCounts={docCountsByPatientId}
                  docCountsStatus={docCountsStatus}
                  enableSearch
                  hasMore={Boolean(patientCursor)}
                  choose={(p) => {
                    selectPatient(p);
                    setSection('timeline');
                  }}
                />
              )}
              {patientCursor && (
                <button
                  className="secondary more"
                  disabled={patientsLoading || morePatientsBusy}
                  onClick={() => void morePatients()}
                >
                  {morePatientsBusy ? 'Loading…' : 'Load more patients'}
                </button>
              )}
            </>
          )}

          {role === 'doctor' &&
            (section === 'timeline' ||
              section === 'documents' ||
              section === 'workflow' ||
              section === 'tasks') && (
              <PatientContextBar
                patients={patients}
                selected={selected}
                patientCursor={patientCursor}
                morePatientsBusy={patientsLoading || morePatientsBusy}
                selectedDocCount={selectedDocCount}
                onSelect={(p) => selectPatient(p)}
                onMorePatients={() => void morePatients()}
              />
            )}

          {role === 'doctor' && section === 'timeline' && (
            <>
              {!selected ? (
                <div className="card empty">
                  Select an assigned patient above to view their longitudinal measurement timeline.
                </div>
              ) : (
                <>
                  <div className="patient-banner">
                    <div className="patient-avatar">{selectedDisplayName.charAt(0)}</div>
                    <div>
                      <h3>{selectedDisplayName}</h3>
                      <p>
                        <span className="ref-badge">{selected.external_ref}</span> · Patient record ·{' '}
                        {selected.observation_count} recorded observation(s)
                        {typeof selectedDocCount === 'number'
                          ? ` · ${selectedDocCount} document(s)`
                          : ''}
                      </p>
                    </div>
                    <Status>assigned</Status>
                  </div>

                  <div className="card">
                    <div className="card-title">
                      <div>
                        <div className="eyebrow">LONGITUDINAL SERIES &amp; PROVENANCE</div>
                        <h3>Observation history</h3>
                        <p>
                          Measurements are plotted as recorded, with explicit provenance labels and
                          no clinical interpretation.
                        </p>
                      </div>
                      <button
                        type="button"
                        className="secondary"
                        disabled={loading}
                        onClick={triggerRefresh}
                      >
                        Refresh
                      </button>
                    </div>
                    {loading ? (
                      <div className="empty">Loading observations…</div>
                    ) : error ? (
                      <div className="empty">Observation history unavailable.</div>
                    ) : (
                      <>
                        <MeasurementChart
                          rows={observations}
                          hasMore={Boolean(obsCursor)}
                        />
                        <Observations rows={observations} />
                        {obsCursor && (
                          <button
                            className="secondary more"
                            disabled={loading || moreObsBusy}
                            onClick={() => void moreObs()}
                          >
                            {moreObsBusy ? 'Loading…' : 'Load more observations'}
                          </button>
                        )}
                      </>
                    )}
                  </div>

                  <div className="card">
                    <div className="card-title">
                      <div>
                        <div className="eyebrow">LONGITUDINAL RECORD SNAPSHOT</div>
                        <h3>Patient timeline</h3>
                        <p>Newest observations returned by the longitudinal timeline endpoint.</p>
                      </div>
                      <span className="icon-box">
                        <NavIcon name="timeline" />
                      </span>
                    </div>
                    {loading ? (
                      <div className="empty">Loading timeline…</div>
                    ) : timeline ? (
                      <Observations rows={timeline.observations} />
                    ) : (
                      <div className="empty">Timeline unavailable.</div>
                    )}
                  </div>
                </>
              )}
            </>
          )}

          {role === 'patient' && section === 'overview' && (
            <>
              <div className="stats">
                <div className="stat">
                  <div className="stat-top">
                    <small>RECORDED CHECK-INS</small>
                    <span className="icon-box">
                      <NavIcon name="checkin" />
                    </span>
                  </div>
                  <strong>{loading ? '…' : observations.length}</strong>
                  <p>Loaded measurement entries</p>
                </div>
                <div className="stat">
                  <div className="stat-top">
                    <small>UPLOADED LAB REPORTS</small>
                    <span className="icon-box teal">
                      <NavIcon name="documents" />
                    </span>
                  </div>
                  <strong>{patientDocsCount === null ? '—' : patientDocsCount}</strong>
                  <p>Submitted for clinician review</p>
                </div>
                <div className="stat">
                  <div className="stat-top">
                    <small>OPEN FOLLOW-UP TASKS</small>
                    <span className="icon-box amber">
                      <NavIcon name="tasks" />
                    </span>
                  </div>
                  <strong>
                    {overviewTasksStatus === 'ready' ? openOverviewTasks.length : '—'}
                  </strong>
                  <p>Clinician-approved action items</p>
                </div>
              </div>

              <div className="patient-overview-strip card">
                <div>
                  <div className="eyebrow">PATIENT PORTAL OVERVIEW</div>
                  <h2>Your longitudinal health record</h2>
                  <p>
                    Submit home measurements, upload laboratory reports for doctor review, and view
                    your approved follow-up summaries.
                  </p>
                </div>
                <div className="actions">
                  <button type="button" onClick={() => setSection('checkin')}>
                    Record a check-in →
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setSection('tasks')}
                  >
                    View tasks &amp; summaries
                  </button>
                </div>
              </div>

              <div className="section-heading">
                <div>
                  <h2>Recent check-ins</h2>
                  <p>Submitted entries are labelled self-reported until reviewed by your doctor.</p>
                </div>
                <button className="text-button" onClick={() => setSection('checkin')}>
                  Record new →
                </button>
              </div>
              <div className="card">
                {loading ? (
                  <div className="empty">Loading check-ins…</div>
                ) : error ? (
                  <div className="empty">Check-in history unavailable.</div>
                ) : (
                  <>
                    <MeasurementChart rows={observations} hasMore={Boolean(obsCursor)} />
                    <Observations rows={observations} />
                  </>
                )}
                {obsCursor && (
                  <button
                    className="secondary more"
                    disabled={loading || moreObsBusy}
                    onClick={() => void moreObs()}
                  >
                    {moreObsBusy ? 'Loading…' : 'Load more check-ins'}
                  </button>
                )}
              </div>
            </>
          )}

          {role === 'patient' && section === 'checkin' && (
            <>
              <CheckIn token={session.access_token} onSaved={triggerRefresh} />
              <div className="card">
                <div className="eyebrow">RECORDED MEASUREMENTS</div>
                <h3>Your check-in history</h3>
                <p>Self-reported entries are validated for format only and are not doctor-verified.</p>
                {loading ? (
                  <div className="empty">Loading check-ins…</div>
                ) : error ? (
                  <div className="empty">Check-in history unavailable.</div>
                ) : (
                  <Observations rows={observations} />
                )}
                {obsCursor && (
                  <button
                    className="secondary more"
                    disabled={loading || moreObsBusy}
                    onClick={() => void moreObs()}
                  >
                    {moreObsBusy ? 'Loading…' : 'Load more check-ins'}
                  </button>
                )}
              </div>
            </>
          )}

          {section === 'documents' &&
            (role === 'patient' ? (
              <>
                <Upload token={session.access_token} onSaved={triggerRefresh} />
                <DocumentList token={session.access_token} revision={revision} />
              </>
            ) : role === 'doctor' ? (
              selected ? (
                <DocumentReview
                  key={selected.id}
                  token={session.access_token}
                  patient={selected}
                  revision={revision}
                  onVerified={triggerRefresh}
                />
              ) : (
                <div className="card empty">Select a patient to review documents.</div>
              )
            ) : null)}

          {section === 'workflow' && role === 'doctor' && (
            <WorkflowPanel
              key={selected?.id || 'none'}
              token={session.access_token}
              patient={selected}
              revision={revision}
            />
          )}

          {section === 'tasks' &&
            (role === 'patient' ? (
              <FollowUps token={session.access_token} />
            ) : selected ? (
              <FollowUps
                key={selected.id}
                token={session.access_token}
                patientId={selected.id}
              />
            ) : (
              <div className="card empty">Select a patient to view follow-ups.</div>
            ))}

          <footer>
            Academic prototype <span>•</span> Synthetic data <span>•</span> Not for clinical use
            <span>•</span> EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE
          </footer>
        </div>
      </main>
    </div>
  );
      }
