import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { ApiError, type Patient } from '../services/api';
import {
  workflow,
  type Decision,
  type DemoReview,
  type EvidenceRef,
  type FollowUp,
  type Readiness,
  type Run,
  type RunSummary,
  type Task,
  type WorkflowStatus,
} from '../services/workflow';
import {
  describeDraftingOutcome,
  formatDateTime,
  formatDisplayName,
  formatFactValueUnit,
  formatFieldName,
  formatMeasureName,
  formatSignedDelta,
  formatValueWithUnit,
  shortId,
} from '../utils/format';

const message = (e: unknown) =>
  e instanceof ApiError && e.status === 404
    ? 'Workflow API unavailable or resource not found. Check that the demo workflow is enabled and retry.'
    : e instanceof Error
      ? e.message
      : 'Request failed.';

function Alert({ error, retry }: { error: string; retry?: () => void }) {
  return error ? (
    <div className="error" role="alert">
      <span>{error}</span>
      {retry && (
        <button type="button" className="secondary" onClick={retry}>
          Retry
        </button>
      )}
    </div>
  ) : null;
}

function Evidence({ refs }: { refs: EvidenceRef[] }) {
  if (!refs.length) {
    return <span className="subtle">Evidence unavailable</span>;
  }
  return (
    <ul className="citations">
      {refs.map((r, i) => {
        const isDoc = r.kind === 'document_span';
        return (
          <li key={i} className="citation-item">
            <span className="citation-main">
              <span className="citation-badge">
                {isDoc ? 'Document source' : r.kind.replaceAll('_', ' ')}
              </span>
              {r.page_index != null && <span>Page {r.page_index + 1}</span>}
              {r.extractor && <span className="citation-engine">{r.extractor}</span>}
              {r.raw_text && (
                <q className="citation-excerpt">{r.raw_text}</q>
              )}
              {!isDoc && r.observation_id && (
                <span>Observation #{shortId(r.observation_id)}</span>
              )}
            </span>
            <details className="tech-inline">
              <summary>Provenance IDs &amp; offsets</summary>
              <span>
                {r.kind.replaceAll('_', ' ')}{' '}
                {r.document_id && `· document ${r.document_id}`}{' '}
                {r.observation_id && `· observation ${r.observation_id}`}{' '}
                {r.page_index != null && `· page ${r.page_index + 1}`}{' '}
                {r.char_start != null && `· span ${r.char_start}–${r.char_end ?? '—'}`}{' '}
                {r.extractor && `· ${r.extractor}`}
              </span>
            </details>
          </li>
        );
      })}
    </ul>
  );
}

interface StageItem {
  number: number;
  label: string;
  detail: string;
  state: 'completed' | 'active' | 'blocked' | 'failed' | 'pending';
}

function deriveWorkflowStages(
  run: Run | null,
  readiness: Readiness | null,
  selectedDocsCount: number,
  busy: boolean,
): { overallLabel: string; overallTone: string; stages: StageItem[] } {
  if (busy && !run) {
    return {
      overallLabel: 'Executing',
      overallTone: 'info',
      stages: [
        { number: 1, label: 'Select evidence', detail: 'Submitted', state: 'completed' },
        { number: 2, label: 'Check evidence readiness', detail: 'Evaluating on server', state: 'active' },
        { number: 3, label: 'Compare measurements', detail: 'Pending', state: 'pending' },
        { number: 4, label: 'Review findings', detail: 'Pending', state: 'pending' },
        { number: 5, label: 'Prepare follow-up summary', detail: 'Pending', state: 'pending' },
        { number: 6, label: 'Clinician decision', detail: 'Pending', state: 'pending' },
        { number: 7, label: 'Finalize follow-up', detail: 'Pending', state: 'pending' },
      ],
    };
  }

  if (!run) {
    const hasBlockedDocs = Boolean(
      readiness && readiness.documents.length > 0 && readiness.documents.every((d) => !d.selectable),
    );
    return {
      overallLabel: hasBlockedDocs ? 'Blocked by verification' : 'Ready to configure',
      overallTone: hasBlockedDocs ? 'warning' : 'neutral',
      stages: [
        {
          number: 1,
          label: 'Select evidence',
          detail: selectedDocsCount > 0 ? `${selectedDocsCount} document(s) selected` : 'Choose verified documents',
          state: hasBlockedDocs ? 'blocked' : 'active',
        },
        {
          number: 2,
          label: 'Check evidence readiness',
          detail: hasBlockedDocs ? 'Document review required' : 'Waiting for run',
          state: hasBlockedDocs ? 'blocked' : 'pending',
        },
        { number: 3, label: 'Compare measurements', detail: 'Waiting for run', state: 'pending' },
        { number: 4, label: 'Review findings', detail: 'Waiting for run', state: 'pending' },
        { number: 5, label: 'Prepare follow-up summary', detail: 'Waiting for run', state: 'pending' },
        { number: 6, label: 'Clinician decision', detail: 'Waiting for run', state: 'pending' },
        { number: 7, label: 'Finalize follow-up', detail: 'Waiting for run', state: 'pending' },
      ],
    };
  }

  const gateProceed = run.gate?.decision === 'proceed';
  const gateBlocked = run.status === 'needs_verification' || run.gate?.decision === 'halt';
  const hasEvidence = Boolean(run.evidence);
  const reviewExecuted = run.demo_review?.execution_status === 'executed';
  const reviewDenied = run.demo_review?.execution_status === 'denied';
  const hasDraft = Boolean(run.draft);
  const isAwaiting = run.status === 'awaiting_decision';
  const isCompleted = run.status === 'completed';
  const isRejected =
    isCompleted &&
    Boolean(
      run.approval &&
        typeof run.approval === 'object' &&
        (run.approval as { decision?: string }).decision === 'reject',
    );
  const isFailed = run.status === 'failed_terminal' || run.status === 'failed_retryable';

  const overallLabel = isRejected
    ? 'Rejected by clinician'
    : isCompleted
      ? 'Finalized'
      : isAwaiting
        ? 'Awaiting clinician decision'
        : gateBlocked
          ? 'Blocked · Document review required'
          : isFailed
            ? 'Failed'
            : run.status.replaceAll('_', ' ');

  const overallTone = isRejected
    ? 'warning'
    : isCompleted
      ? 'positive'
      : isAwaiting
        ? 'info'
        : gateBlocked
          ? 'warning'
          : isFailed
            ? 'danger'
            : 'neutral';

  return {
    overallLabel,
    overallTone,
    stages: [
      {
        number: 1,
        label: 'Select evidence',
        detail: 'Sources bound to run',
        state: 'completed',
      },
      {
        number: 2,
        label: 'Check evidence readiness',
        detail: gateProceed
          ? 'Verified & clear'
          : gateBlocked
            ? `${run.gate?.blocking_fact_count ?? 1} blocker(s)`
            : 'Failed',
        state: gateProceed ? 'completed' : gateBlocked ? 'blocked' : 'failed',
      },
      {
        number: 3,
        label: 'Compare measurements',
        detail: hasEvidence
          ? `${run.evidence?.comparisons.length ?? 0} comparison(s)`
          : 'Not reached',
        state: hasEvidence ? 'completed' : 'pending',
      },
      {
        number: 4,
        label: 'Review findings',
        detail: reviewExecuted
          ? `${run.demo_review.items.length} prompt(s)`
          : reviewDenied
            ? 'Denied (DR-006)'
            : 'Not executed',
        state: reviewExecuted ? 'completed' : reviewDenied ? 'failed' : 'pending',
      },
      {
        number: 5,
        label: 'Prepare follow-up summary',
        detail: hasDraft
          ? run.draft?.provider === 'ollama'
            ? 'Local AI assisted'
            : 'Template fallback'
          : 'Not generated',
        state: hasDraft ? 'completed' : isFailed ? 'failed' : 'pending',
      },
      {
        number: 6,
        label: 'Clinician decision',
        detail: isCompleted
          ? isRejected
            ? 'Rejected'
            : 'Approved'
          : isAwaiting
            ? 'Action required'
            : 'Waiting',
        state: isCompleted ? 'completed' : isAwaiting ? 'active' : 'pending',
      },
      {
        number: 7,
        label: 'Finalize follow-up',
        detail: isCompleted
          ? isRejected
            ? 'Closed without summary'
            : `${run.tasks.length} task(s) · summary saved`
          : 'Pending decision',
        state: isCompleted ? 'completed' : 'pending',
      },
    ],
  };
}

export function DemoReviewPanel({
  review,
  observationIds,
}: {
  review: DemoReview | null | undefined;
  observationIds: string[];
}) {
  if (!review) {
    return (
      <div className="card">
        <h3>Academic demo review prompts</h3>
        <p>Review result unavailable. General runtime rules are not activated.</p>
      </div>
    );
  }

  return (
    <div className="card review-panel">
      <div className="card-title">
        <div>
          <div className="eyebrow">STEP 4 · SEPARATE SYNTHETIC DEMO EVALUATION</div>
          <h3>Academic demo review prompts</h3>
          <p>
            Not clinical risk assessment or medical advice. The general runtime policy remains
            unapproved; general runtime rules are not activated.
          </p>
        </div>
        <span
          className={`status ${
            review.execution_status === 'executed'
              ? 'status--ok'
              : review.execution_status === 'denied'
                ? 'status--danger'
                : 'status--neutral'
          }`}
        >
          {review.execution_status.replaceAll('_', ' ')}
        </span>
      </div>

      <div className="policy-split-grid">
        <div className="policy-box policy-box--demo">
          <span className="policy-box__label">Synthetic Demonstration Rules</span>
          <strong>
            {review.execution_status === 'executed'
              ? `Executed (${review.policy?.policy_version ?? 'demo-policy-1.1.0'})`
              : review.execution_status.replaceAll('_', ' ')}
          </strong>
          <small>
            Read-only evaluation over run-scoped observations using arbitrary synthetic parameters.
          </small>
        </div>
        <div className="policy-box policy-box--general">
          <span className="policy-box__label">General Runtime Clinical Policy</span>
          <strong>Unapproved · Not Activated</strong>
          <small>
            General clinical decision rules are never executed in this academic prototype.
          </small>
        </div>
      </div>

      {review.execution_status === 'executed' ? (
        <>
          <p className="review-count-line">
            Actual review item count: <strong>{review.items.length}</strong>
          </p>
          {review.policy && <p className="subtle">{review.policy.notice}</p>}
          <div className="rule-counts">
            {Object.entries(review.counts_by_rule).map(([rule, count]) => (
              <span
                className={`status ${count && count > 0 ? 'status--warn' : 'status--neutral'}`}
                key={rule}
              >
                {rule}: {count}
              </span>
            ))}
          </div>
          {review.items.length ? (
            <div className="review-items-list">
              {review.items.map((item) => (
                <div className="fact review-item-card" key={item.dedupe_key}>
                  <div className="fact-head">
                    <strong>
                      {item.rule_id} · {item.workflow_hint.replaceAll('_', ' ')}
                    </strong>
                    <span className="status status--warn">
                      {item.trust_basis.replaceAll('_', ' ')}
                    </span>
                  </div>
                  <p className="review-item-message">{item.message}</p>
                  <p className="subtle">
                    Reason: {item.reason_code.replaceAll('_', ' ')} · stored document lineage
                    proved: {item.stored_lineage_proved ? 'yes' : 'no'}
                  </p>
                  <ul className="citations">
                    {item.evidence.length ? (
                      item.evidence.map((ref) => {
                        const id = ref.startsWith('observation:')
                          ? ref.slice('observation:'.length)
                          : '';
                        return (
                          <li key={ref}>
                            {id && observationIds.includes(id) ? (
                              <a href={`#observation-${id}`}>{ref}</a>
                            ) : (
                              <>{ref} (not in visible observation list)</>
                            )}
                          </li>
                        );
                      })
                    ) : (
                      <li>Evidence unavailable</li>
                    )}
                  </ul>
                </div>
              ))}
            </div>
          ) : (
            <div className="empty-inline">
              <p>No demo review prompts triggered.</p>
              <small>All compared measurements remained within the synthetic demo parameters.</small>
            </div>
          )}
        </>
      ) : review.execution_status === 'not_executed' ? (
        <p className="review-status-note">
          Demo review rules were not executed. Reason: {review.not_executed_reason || 'unavailable'}.
        </p>
      ) : review.execution_status === 'denied' ? (
        <div className="warning">
          Demo review denied: {review.denial_reason || 'reason unavailable'}. No review result is
          asserted.
        </div>
      ) : (
        <p className="review-status-note">
          Demo review result unavailable. No review result is asserted.
        </p>
      )}

      <details className="tech-details">
        <summary>Synthetic policy parameters, exclusions &amp; technical metadata</summary>
        <p>
          Execution status: <strong>{review.execution_status.replaceAll('_', ' ')}</strong> ·
          Evaluator: {review.evaluator}
        </p>
        {review.policy && (
          <>
            <p>
              Policy: {review.policy.policy_version} · scope: {review.policy.scope} · reference:{' '}
              <code>{review.policy.policy_reference_sha256}</code>
            </p>
            <p>
              Review items persisted as standalone records:{' '}
              {review.review_items_persisted ? 'yes' : 'no'}; DR-006: {review.policy.dr006_policy}.
              Review snapshot is part of run history.
            </p>
            <p>
              Evaluated rules: {review.policy.evaluated_rule_ids.join(', ')} · authorization:{' '}
              {review.policy.authorization_ref}
            </p>
            <p>
              Stored scope: {review.scoped_observation_count} observations (
              {review.selected_observation_count} selected;{' '}
              {review.eligible_history_observation_count} eligible history),{' '}
              {review.active_fact_count} active facts. The visible observation list can be
              truncated.
            </p>
            <pre className="evidence">{JSON.stringify(review.policy.parameters, null, 2)}</pre>
          </>
        )}
        <h4>Review exclusions</h4>
        {review.exclusions.length ? (
          review.exclusions.map((e, i) => (
            <p key={i}>
              {e.layer} · observation {e.observation_id} · {e.reason_code}
            </p>
          ))
        ) : (
          <p>No exclusions returned.</p>
        )}
      </details>
    </div>
  );
}

function RunDetail({
  run,
  token,
  updated,
}: {
  run: Run;
  token: string;
  updated: (run: Run) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [decision, setDecision] = useState<Decision['decision']>('approve');
  const lock = useRef(false);

  async function revalidate() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      updated(await workflow.revalidate(token, run.run_id));
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  async function decide(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (lock.current) return;
    const form = new FormData(e.currentTarget);
    const val = (key: string) => {
      const v = form.get(key);
      return typeof v === 'string' ? v.trim() : '';
    };
    const body: Decision = { decision };
    const reason = val('reason');
    if (reason) body.reason = reason;
    if (decision === 'edit') body.edited_summary = val('edited_summary');
    if (decision !== 'reject') {
      body.create_follow_up_task = form.has('create_task');
      const title = val('task_title');
      const due = val('due_date');
      const note = val('task_note');
      if (title) body.task_title = title;
      if (due) body.task_due_date = due;
      if (note) body.task_note = note;
    }
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      updated(await workflow.decision(token, run.run_id, body));
    } catch (err) {
      setError(message(err));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  const draftPresentation = describeDraftingOutcome(run.draft, run.status);

  return (
    <>
      <div className="card">
        <div className="card-title">
          <div>
            <div className="eyebrow">STAGE 2 · EVIDENCE READINESS &amp; RUN STATUS</div>
            <h3>{run.status.replaceAll('_', ' ')}</h3>
            <p>
              Evaluation timestamp: {formatDateTime(run.as_of_utc)} · Comparisons are factual
              records, not clinical interpretation.
            </p>
          </div>
          <span className="status">{run.current_node ? run.current_node.replaceAll('_', ' ') : 'Completed'}</span>
        </div>

        {run.halt_reason && (
          <div className="warning">
            <strong>Workflow paused:</strong> {run.halt_reason.replaceAll('_', ' ')}
          </div>
        )}

        <div className="gate-summary-bar">
          <div>
            <span className="gate-summary-bar__label">Evidence readiness</span>
            <strong>
              {run.gate
                ? `${run.gate.decision.toUpperCase()} · ${run.gate.blocking_fact_count} blocking fact(s)`
                : 'Readiness evaluation unavailable'}
              {run.gate?.unavailable_reason ? ` (${run.gate.unavailable_reason})` : ''}
            </strong>
          </div>
          <div>
            <span className="gate-summary-bar__label">General Runtime Policy</span>
            <strong>
              {run.policy_status} · review rules {run.rules_executed ? 'executed' : 'not executed'}
            </strong>
          </div>
        </div>

        {run.gate && run.gate.issues.length > 0 && (
          <details className="tech-details">
            <summary>Blocking gate issue details ({run.gate.issues.length})</summary>
            {run.gate.issues.map((issue, i) => (
              <pre className="evidence" key={i}>
                {JSON.stringify(issue, null, 2)}
              </pre>
            ))}
          </details>
        )}

        <details className="tech-details">
          <summary>Run identifier &amp; technical state</summary>
          <p>
            Run ID: <code>{run.run_id}</code> · As of UTC: <code>{run.as_of_utc}</code> · Active
            node: <code>{run.current_node || 'none'}</code>
          </p>
        </details>

        {run.allowed_actions.includes('revalidate') && (
          <div className="actions" style={{ marginTop: '12px' }}>
            <button disabled={busy} onClick={() => void revalidate()}>
              {busy ? 'Revalidating…' : 'Revalidate after verification'}
            </button>
          </div>
        )}
        <Alert error={error} />
      </div>

      <div className="card">
        <div className="eyebrow">STEP 3 · LONGITUDINAL COMPARISONS &amp; SOURCE EVIDENCE</div>
        <h3>Verified facts &amp; evidence</h3>
        {run.evidence ? (
          <>
            {run.evidence.verified_facts.length ? (
              <div className="facts-grid">
                {run.evidence.verified_facts.map((f) => (
                  <div className="fact fact-card-compact" key={f.fact_id}>
                    <div className="fact-head">
                      <strong>
                        {formatFieldName(f.field_name)}:{' '}
                        {formatFactValueUnit(f.field_name, f.normalized_value, f.unit)}
                      </strong>
                      <span className="status status--ok">{f.verification_status}</span>
                    </div>
                    <Evidence refs={f.evidence} />
                    <details className="tech-inline">
                      <summary>Fact ID</summary>
                      <span>fact {f.fact_id}</span>
                    </details>
                  </div>
                ))}
              </div>
            ) : (
              <p>No verified facts returned.</p>
            )}

            <h3 style={{ marginTop: '24px' }}>Observation comparisons</h3>
            {run.evidence.comparisons.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>MEASURE</th>
                      <th>BASELINE</th>
                      <th>CURRENT</th>
                      <th>DELTA</th>
                      <th>TRUST BASIS</th>
                      <th>EVIDENCE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {run.evidence.comparisons.map((c, i) => (
                      <tr key={i}>
                        <td>
                          <strong>{formatMeasureName(c.measure_type)}</strong>
                        </td>
                        <td>{formatValueWithUnit(c.baseline_value, c.unit)}</td>
                        <td>{formatValueWithUnit(c.current_value, c.unit)}</td>
                        <td>
                          {c.comparable ? (
                            <span className="delta-pill">
                              {formatSignedDelta(c.delta, c.unit)}
                            </span>
                          ) : (
                            <span className="subtle">
                              Not comparable: {c.incomparable_reason ?? 'reason unavailable'}
                            </span>
                          )}
                        </td>
                        <td>
                          <span
                            className={`status ${
                              c.trust_basis === 'doctor_verified'
                                ? 'status--ok'
                                : 'status--warn'
                            }`}
                          >
                            {c.trust_basis.replaceAll('_', ' ')}
                          </span>
                        </td>
                        <td>
                          <Evidence refs={c.evidence} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>No comparisons returned. {run.evidence.no_current_reason}</p>
            )}

            <details className="tech-details">
              <summary>
                Selected observations ({run.evidence.observations.length}) &amp; exclusions (
                {run.evidence.exclusions.length})
              </summary>
              {run.evidence.observations.map((o) => (
                <p id={`observation-${o.observation_id}`} key={o.observation_id}>
                  <strong>{formatMeasureName(o.measure_type)}:</strong>{' '}
                  {formatValueWithUnit(o.value, o.unit)} ·{' '}
                  {o.trust_level === 'self_reported_validated' ? 'self-reported' : o.trust_level} ·{' '}
                  {formatDateTime(o.measured_at)} · <code>{o.observation_id}</code>
                </p>
              ))}
              {run.evidence.exclusions.map((x, i) => (
                <pre key={i}>{JSON.stringify(x, null, 2)}</pre>
              ))}
            </details>
          </>
        ) : (
          <p>Evidence unavailable for this run.</p>
        )}
      </div>

      <DemoReviewPanel
        review={run.demo_review}
        observationIds={run.evidence?.observations.map((o) => o.observation_id) || []}
      />

      <div className="card">
        <div className="card-title">
          <div>
            <div className="eyebrow">STEP 5 · EVIDENCE-BOUND FOLLOW-UP SUMMARY</div>
            <h3>Grounded draft</h3>
          </div>
          <span className={`status status--${draftPresentation.tone}`}>
            {draftPresentation.badge}
          </span>
        </div>

        <div
          className={`draft-callout draft-callout--${draftPresentation.tone}`}
          data-testid={`draft-status-${draftPresentation.kind}`}
        >
          <strong>{draftPresentation.headline}</strong>
          <p>{draftPresentation.explanation}</p>
        </div>

        {run.draft ? (
          <>
            <p className="draft-meta-line">
              Provider: <strong>{run.draft.provider}</strong> · model: {run.draft.model || 'none'} ·{' '}
              {run.draft.execution_status}
            </p>
            <div className="claims-list">
              {run.draft.claims.map((c, i) => (
                <div className="fact claim-card" key={i}>
                  <div className="claim-card__head">
                    <span className="claim-index">Claim {i + 1}</span>
                  </div>
                  <p className="claim-text">{c.text}</p>
                  <Evidence refs={c.evidence} />
                </div>
              ))}
            </div>
            {run.draft.uncertainties.length > 0 && (
              <div className="uncertainties-box">
                <strong>Recorded uncertainties &amp; context</strong>
                {run.draft.uncertainties.map((u, i) => (
                  <p key={i}>• {u}</p>
                ))}
              </div>
            )}
            <div className="non-assertion-box">
              {run.draft.not_asserted.map((n, i) => (
                <p key={i}>{n}</p>
              ))}
              <small>{run.draft.disclaimer}</small>
            </div>
          </>
        ) : (
          <p>Draft unavailable. No approval or final summary is implied.</p>
        )}

        {run.final_summary && (
          <div className="approved-summary-highlight">
            <div className="eyebrow">FINALIZED CLINICIAN RECORD</div>
            <strong>Doctor-approved final summary</strong>
            <p className="summary-text">{run.final_summary}</p>
          </div>
        )}
      </div>

      {run.allowed_actions.includes('decision') && (
        <div className="card decision-card">
          <div className="card-title">
            <div>
              <div className="eyebrow">STEP 6 · MANDATORY HUMAN-IN-THE-LOOP APPROVAL</div>
              <h3>Doctor decision</h3>
              <p>
                Only an explicit doctor decision can finalize a follow-up summary or create a
                patient task.
              </p>
            </div>
            <span className="status status--info">Clinician review required</span>
          </div>
          <form
            onSubmit={(e) => {
              void decide(e);
            }}
          >
            <label>
              Decision
              <select
                value={decision}
                onChange={(e) => setDecision(e.target.value as Decision['decision'])}
              >
                <option value="approve">Approve draft</option>
                <option value="edit">Edit and approve</option>
                <option value="reject">Reject</option>
              </select>
            </label>
            {decision === 'edit' && (
              <label>
                Edited summary
                <textarea
                  name="edited_summary"
                  maxLength={4000}
                  required
                  defaultValue={run.draft?.claims.map((c) => c.text).join('\n') || ''}
                />
              </label>
            )}
            <label>
              Reason (optional)
              <input
                name="reason"
                maxLength={500}
                placeholder="Document your review rationale (optional)"
              />
            </label>
            {decision !== 'reject' && (
              <div className="task-builder-box">
                <label className="check">
                  <input type="checkbox" name="create_task" defaultChecked /> Create in-app
                  follow-up task for the patient
                </label>
                <div className="form-grid">
                  <label>
                    Task title (optional)
                    <input
                      name="task_title"
                      maxLength={160}
                      placeholder="e.g., Review approved follow-up summary"
                    />
                  </label>
                  <label>
                    Due date (optional)
                    <input type="date" name="due_date" />
                  </label>
                </div>
                <label>
                  Task note (optional)
                  <input
                    name="task_note"
                    maxLength={500}
                    placeholder="Additional non-clinical instructions for the synthetic task"
                  />
                </label>
              </div>
            )}
            <button disabled={busy}>
              {busy ? 'Recording…' : 'Record doctor decision'}
            </button>
          </form>
          <Alert error={error} />
        </div>
      )}

      <div className="card">
        <div className="card-title">
          <div>
            <div className="eyebrow">TECHNICAL DETAILS</div>
            <h3>Actual execution trace</h3>
            <p>Expandable node-by-node execution record returned by the workflow graph.</p>
          </div>
          <span className="status status--neutral">{run.events.length} step(s)</span>
        </div>
        {run.events.length ? (
          run.events.map((event, i) => (
            <details key={i} className="trace-step">
              <summary>
                <span>
                  <strong>
                    {i + 1}. {event.node.replaceAll('_', ' ')}
                  </strong>{' '}
                  · {event.outcome}
                </span>
                <small>{formatDateTime(event.started_at)}</small>
              </summary>
              <p>
                Started: {event.started_at} · Ended: {event.ended_at} · Tools:{' '}
                {event.tools_called.join(', ') || 'none'}
              </p>
              <pre className="evidence">{JSON.stringify(event.detail, null, 2)}</pre>
            </details>
          ))
        ) : (
          <p>Trace unavailable.</p>
        )}
        {run.errors.map((e, i) => (
          <pre className="error" key={i}>
            {JSON.stringify(e, null, 2)}
          </pre>
        ))}
      </div>
    </>
  );
}

export function WorkflowPanel({
  token,
  patient,
  revision = 0,
}: {
  token: string;
  patient: Patient | null;
  revision?: number;
}) {
  const [status, setStatus] = useState<WorkflowStatus | null>(null);
  const [readiness, setReadiness] = useState<Readiness | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [docs, setDocs] = useState<string[]>([]);
  const [obs, setObs] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const lock = useRef(false);
  const key = useRef<{ payload: string; key: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const s = await workflow.status(token);
      setStatus(s);
      if (patient) {
        const [r, h] = await Promise.all([
          workflow.readiness(token, patient.id),
          workflow.runs(token, patient.id),
        ]);
        setReadiness(r);
        setRuns(h.items);
        setDocs([]);
        setObs(r.default_observation_ids);
      } else {
        setReadiness(null);
        setRuns([]);
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }, [token, patient]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load, revision]);

  async function execute() {
    if (!patient || lock.current) return;
    const payload = JSON.stringify([patient.id, docs, obs]);
    if (!key.current || key.current.payload !== payload) {
      key.current = { payload, key: crypto.randomUUID() };
    }
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      const result = await workflow.create(
        token,
        patient.id,
        docs,
        obs,
        key.current.key,
      );
      setRun(result);
      key.current = null;
      const h = await workflow.runs(token, patient.id);
      setRuns(h.items);
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  async function open(id: string) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      setRun(await workflow.run(token, id));
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  async function updated(r: Run) {
    setRun(r);
    if (patient) {
      try {
        setRuns((await workflow.runs(token, patient.id)).items);
      } catch (e) {
        setError(message(e));
      }
    }
  }

  const toggle = (v: string, list: string[], set: (v: string[]) => void) =>
    set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  const stageInfo = deriveWorkflowStages(run, readiness, docs.length, busy);

  return (
    <>
      <div className="card">
        <div className="card-title">
          <div>
            <div className="eyebrow">GUIDED FOLLOW-UP WORKFLOW</div>
            <h3>Workflow readiness &amp; stage progression</h3>
            <p>
              Select an assigned patient, verify their lab documents, and execute an evidence-bound
              follow-up review.
            </p>
          </div>
          <div className="actions">
            <span className={`status status--${stageInfo.overallTone}`}>
              {stageInfo.overallLabel}
            </span>
            <button
              type="button"
              className="secondary"
              disabled={loading || busy}
              onClick={() => void load()}
            >
              Refresh
            </button>
          </div>
        </div>

        <ol className="workflow-stepper" aria-label="Workflow stages">
          {stageInfo.stages.map((st) => (
            <li
              key={st.number}
              className={`workflow-step workflow-step--${st.state}`}
            >
              <span className="workflow-step__num">
                {st.state === 'completed' ? '✓' : st.number}
              </span>
              <div className="workflow-step__body">
                <strong>{st.label}</strong>
                <small>{st.detail}</small>
              </div>
            </li>
          ))}
        </ol>

        {loading ? (
          <p>Loading workflow status…</p>
        ) : (
          status && (
            <div className="workflow-runtime-strip">
              <div className="runtime-pill">
                <span className="runtime-pill__label">Configured Drafting Runtime</span>
                <strong>
                  {status.drafting.active_mode === 'ollama'
                    ? `Local Ollama (${status.drafting.configured_model || 'qwen2.5:3b-instruct'})`
                    : 'Deterministic Template'}
                </strong>
                <small>
                  Fallback {status.drafting.fallback_enabled ? 'enabled' : 'disabled'} · model:{' '}
                  {status.drafting.configured_model || 'none'}
                </small>
              </div>
              <div className="runtime-pill">
                <span className="runtime-pill__label">Demo Review Policy</span>
                <strong>{status.demo_review.policy_version}</strong>
                <small>{status.demo_review.notice}</small>
              </div>
              <div className="runtime-pill">
                <span className="runtime-pill__label">General Runtime Policy</span>
                <strong>{status.policy_status}</strong>
                <small>
                  general runtime rules {status.rules_executed ? 'executed' : 'not activated'}
                </small>
              </div>
              <details className="tech-details" style={{ gridColumn: '1 / -1' }}>
                <summary>System configuration &amp; backend limitations</summary>
                <p>
                  Lifecycle: {status.lifecycle} · general policy: {status.policy_status} · general
                  runtime rules {status.rules_executed ? 'executed' : 'not activated'}
                </p>
                <p>
                  Configured drafting mode: {status.drafting.active_mode} · model:{' '}
                  {status.drafting.configured_model || 'none'} · fallback{' '}
                  {status.drafting.fallback_enabled ? 'enabled' : 'disabled'}
                </p>
                {status.limitations.map((l, i) => (
                  <p key={i}>• {l}</p>
                ))}
              </details>
            </div>
          )
        )}
        <Alert error={error} retry={() => void load()} />
      </div>

      {!patient ? (
        <div className="card empty">Select an assigned patient from Patients to continue.</div>
      ) : (
        readiness && (
          <>
            <div className="card">
              <div className="eyebrow">
                STAGE 1 · SELECT EVIDENCE · {formatDisplayName(patient.display_name)}
              </div>
              <h3>Choose verified documents</h3>
              <p>
                Readiness evaluated as of {formatDateTime(readiness.as_of_utc)}. At least one
                doctor-verified document is required to start a run.
              </p>
              {readiness.documents.length ? (
                <div className="choices-list">
                  {readiness.documents.map((d) => (
                    <div
                      className={`choice-card ${
                        docs.includes(d.meta.id)
                          ? 'choice-card--selected'
                          : !d.selectable
                            ? 'choice-card--blocked'
                            : ''
                      }`}
                      key={d.meta.id}
                    >
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={docs.includes(d.meta.id)}
                          disabled={!d.selectable || busy}
                          onChange={() => toggle(d.meta.id, docs, setDocs)}
                        />
                        <span>
                          <strong>{d.meta.filename}</strong> ·{' '}
                          {d.meta.extraction_status.replaceAll('_', ' ')} ·{' '}
                          {d.verified_fact_count}/{d.active_fact_count} verified
                        </span>
                      </label>
                      {!d.selectable && (
                        <p className="warning">
                          Not selectable: {d.blocking_reasons.join(', ') || 'verification required'}{' '}
                          {d.verification_issues
                            .map((i) => `${i.issue_type}: ${i.message}`)
                            .join('; ')}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="empty">
                  No documents found. The patient can upload a synthetic document.
                </div>
              )}

              <h3 style={{ marginTop: '24px' }}>Choose current observations</h3>
              <p>
                Server-suggested latest measurements per type are preselected. Up to six may be
                included in a single run.
              </p>
              <div className="choices-grid">
                {readiness.recent_observations.map((o) => (
                  <label className="check choice-card" key={o.id}>
                    <input
                      type="checkbox"
                      checked={obs.includes(o.id)}
                      disabled={busy || (!obs.includes(o.id) && obs.length >= 6)}
                      onChange={() => toggle(o.id, obs, setObs)}
                    />
                    <span>
                      <strong>{o.measure_type.replaceAll('_', ' ')}</strong> · {o.value} {o.unit} ·{' '}
                      {o.trust_level === 'self_reported_validated'
                        ? 'self-reported'
                        : o.trust_level}{' '}
                      · {formatDateTime(o.measured_at)}
                    </span>
                  </label>
                ))}
              </div>
              <div className="actions" style={{ marginTop: '18px' }}>
                <button
                  disabled={busy || !docs.length || docs.length > 5}
                  onClick={() => void execute()}
                >
                  {busy ? 'Working…' : 'Create and execute run →'}
                </button>
              </div>
              <p className="subtle">
                Execution waits for the real backend response; no simulated progress.
              </p>
            </div>

            <div className="card">
              <div className="card-title">
                <div>
                  <div className="eyebrow">PREVIOUS WORKFLOW EXECUTIONS</div>
                  <h3>Run history</h3>
                </div>
                <span className="status status--neutral">{runs.length} run(s)</span>
              </div>
              {runs.length ? (
                runs.map((r) => (
                  <button
                    className={`patient-row ${run?.run_id === r.run_id ? 'patient-row--active' : ''}`}
                    key={r.run_id}
                    disabled={busy}
                    onClick={() => void open(r.run_id)}
                  >
                    <span className="patient-name">
                      <strong>{r.status.replaceAll('_', ' ')}</strong>
                      <small>
                        Updated {formatDateTime(r.updated_at)} · Run #{shortId(r.run_id)}
                      </small>
                    </span>
                    <span className="run-history-meta">
                      {r.provider || 'Provider unavailable'} · demo review{' '}
                      {r.demo_review_status.replaceAll('_', ' ')}
                      {r.demo_review_status === 'executed'
                        ? ` · ${r.demo_review_item_count} items`
                        : ''}{' '}
                      · {r.task_count} tasks →
                    </span>
                  </button>
                ))
              ) : (
                <p className="empty">No runs for this patient.</p>
              )}
            </div>

            {run && (
              <RunDetail
                key={run.run_id}
                run={run}
                token={token}
                updated={(r) => {
                  void updated(r);
                }}
              />
            )}
          </>
        )
      )}
    </>
  );
}

export function FollowUps({
  token,
  patientId,
}: {
  token: string;
  patientId?: string;
}) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [summaries, setSummaries] = useState<FollowUp[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const lock = useRef(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [t, s] = await Promise.all([
        workflow.tasks(token, patientId),
        workflow.followups(token, patientId),
      ]);
      setTasks(t.items);
      setSummaries(s.items);
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }, [token, patientId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function complete(id: string) {
    if (lock.current) return;
    lock.current = true;
    setBusy(id);
    setError('');
    try {
      await workflow.complete(token, id);
      await load();
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy('');
    }
  }

  const openTasksCount = tasks.filter((t) => t.status === 'open').length;
  const completedTasksCount = tasks.filter((t) => t.status === 'completed').length;

  return (
    <>
      <div className="stats stats--compact">
        <div className="stat">
          <div className="stat-top">
            <small>OPEN FOLLOW-UP TASKS</small>
          </div>
          <strong>{loading ? '…' : openTasksCount}</strong>
          <p>Actionable in-app tasks</p>
        </div>
        <div className="stat">
          <div className="stat-top">
            <small>COMPLETED TASKS</small>
          </div>
          <strong>{loading ? '…' : completedTasksCount}</strong>
          <p>Marked done in workspace</p>
        </div>
        <div className="stat">
          <div className="stat-top">
            <small>APPROVED SUMMARIES</small>
          </div>
          <strong>{loading ? '…' : summaries.length}</strong>
          <p>Clinician-approved follow-ups</p>
        </div>
      </div>

      <div className="card">
        <div className="card-title">
          <div>
            <div className="eyebrow">ACTIONABLE ITEMS</div>
            <h3>Follow-up tasks</h3>
            <p>In-app only. Tasks are created exclusively from explicit approved doctor decisions.</p>
          </div>
          <button
            type="button"
            className="secondary"
            disabled={loading || !!busy}
            onClick={() => void load()}
          >
            Refresh
          </button>
        </div>
        <Alert error={error} retry={() => void load()} />
        {loading ? (
          <p>Loading…</p>
        ) : (
          !error &&
          (tasks.length ? (
            <div className="tasks-list">
              {tasks.map((t) => (
                <div
                  className={`fact task-card ${t.status === 'completed' ? 'task-card--completed' : ''}`}
                  key={t.task_id}
                >
                  <div className="fact-head">
                    <strong>{t.title}</strong>
                    <span
                      className={`status ${
                        t.status === 'completed' ? 'status--ok' : 'status--warn'
                      }`}
                    >
                      {t.status}
                    </span>
                  </div>
                  <p>
                    {t.due_date ? `Due ${t.due_date} · ` : ''}
                    {t.note || 'No additional task note'}
                    {t.completed_at ? ` · Completed ${formatDateTime(t.completed_at)}` : ''}
                  </p>
                  <div className="task-card__footer">
                    {t.status === 'open' && (
                      <button
                        disabled={!!busy}
                        onClick={() => void complete(t.task_id)}
                      >
                        {busy === t.task_id ? 'Completing…' : 'Mark completed'}
                      </button>
                    )}
                    <details className="tech-inline">
                      <summary>Task &amp; run IDs</summary>
                      <span>
                        task {t.task_id} · run {t.workflow_run_id}
                      </span>
                    </details>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="empty">No follow-up tasks available.</div>
          ))
        )}
      </div>

      <div className="card">
        <div className="eyebrow">CLINICIAN-APPROVED RECORDS</div>
        <h3>Approved follow-up summaries</h3>
        <p>Only doctor-approved or doctor-edited follow-up summaries are visible here.</p>
        {loading ? (
          <p>Loading…</p>
        ) : (
          !error &&
          (summaries.length ? (
            <div className="summaries-list">
              {summaries.map((s) => (
                <div className="fact approved-summary-card" key={s.workflow_run_id}>
                  <div className="fact-head">
                    <strong>Approved Follow-Up Summary</strong>
                    <span className="status status--ok">{s.summary_source}</span>
                  </div>
                  <p className="summary-text">{s.final_summary}</p>
                  <p className="subtle">
                    Decided {formatDateTime(s.decided_at)} · Source: {s.summary_source} ·
                    Provider: {s.provider} · Model: {s.model || 'none'} · {s.execution_status}
                  </p>
                  <details className="tech-inline">
                    <summary>Workflow run reference</summary>
                    <span>run {s.workflow_run_id}</span>
                  </details>
                </div>
              ))}
            </div>
          ) : (
            <div className="empty">No approved follow-ups available.</div>
          ))
        )}
      </div>
    </>
  );
}
