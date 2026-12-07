import { request, type Observation } from './api';

const root = '/api/v1/demo/workflow';
const enc = encodeURIComponent;
const post = (body: unknown, key?: string): RequestInit => ({
  method: 'POST',
  headers: key ? { 'Idempotency-Key': key } : {},
  body: JSON.stringify(body),
});

export interface DocumentMeta {
  id: string;
  patient_id: string;
  filename: string;
  mime_type?: string;
  size_bytes?: number;
  page_count?: number | null;
  extraction_status: string;
  uploaded_at: string;
  failure_code: string | null;
  recovery_eligible: boolean;
  recovered_from_document_id: string | null;
}

export interface Issue {
  issue_id: string;
  issue_type: string;
  reason_code?: string;
  message: string;
}

export interface Readiness {
  patient_id: string;
  as_of_utc: string;
  documents: {
    meta: DocumentMeta;
    active_fact_count: number;
    verified_fact_count: number;
    selectable: boolean;
    blocking_reasons: string[];
    verification_issues: Issue[];
  }[];
  recent_observations: Observation[];
  default_observation_ids: string[];
}

export type DemoReviewRuleId =
  | 'DR-001'
  | 'DR-003'
  | 'DR-005'
  | 'DR-008'
  | 'DR-009';
export type DemoReviewStatus =
  | 'executed'
  | 'not_executed'
  | 'unavailable'
  | 'denied';

export interface DemoReviewPolicy {
  policy_version: string;
  policy_reference_sha256: string;
  notice: string;
  scope: string;
  general_runtime_policy_status: string;
  demo_only: true;
  evaluated_rule_ids: DemoReviewRuleId[];
  gated_prohibited_rule_ids: string[];
  dr006_policy: string;
  review_items_persisted: false;
  authorization_ref: string;
  parameters: {
    baseline_lookback_days: number;
    stale_measurement_days: number;
    demo_delta_systolic_mmHg: string;
    demo_delta_diastolic_mmHg: string;
    demo_delta_heart_rate_bpm: string;
    demo_delta_glucose_mgdl: string;
    ocr_confidence_floor: string;
    conflict_tolerance: string;
    max_items_per_type: number;
    demo_as_of_utc: string;
  };
}

export interface DemoReview {
  execution_status: DemoReviewStatus;
  demo_only: true;
  general_runtime_rules_executed: false;
  review_items_persisted: false;
  evaluator: string;
  not_executed_reason: string | null;
  denial_reason: string | null;
  policy: DemoReviewPolicy | null;
  gate_evaluation_id: string | null;
  gate_input_fingerprint_sha256: string | null;
  bridge_input_fingerprint_sha256: string | null;
  input_identity_sha256: string | null;
  output_identity_sha256: string | null;
  history_window_days: number;
  selected_observation_count: number;
  eligible_history_observation_count: number;
  scoped_observation_count: number;
  active_fact_count: number;
  items: {
    display_order: number;
    rule_id: DemoReviewRuleId;
    reason_code: string;
    workflow_hint: string;
    message: string;
    trust_basis: 'doctor_verified' | 'self_reported' | 'mixed';
    evidence: string[];
    evidence_observation_ids: string[];
    stored_lineage_proved: boolean;
    policy_version: string;
    dedupe_key: string;
    demo_only: true;
  }[];
  counts_by_rule: Partial<Record<DemoReviewRuleId, number>>;
  exclusions: {
    layer: string;
    observation_id: string;
    reason_code: string;
  }[];
}

export interface WorkflowStatus {
  demo_review: DemoReviewPolicy;
  enabled: boolean;
  lifecycle: string;
  policy_status: string;
  rules_executed: boolean;
  as_of_utc: string;
  limitations: string[];
  drafting: {
    ollama_configured?: boolean;
    ollama_base_url?: string;
    supported_local_model?: string;
    active_mode: string;
    configured_model: string | null;
    fallback_enabled: boolean;
  };
}

export interface EvidenceRef {
  kind: string;
  document_id?: string | null;
  observation_id?: string | null;
  page_index?: number | null;
  char_start?: number | null;
  char_end?: number | null;
  raw_text?: string | null;
  extractor?: string | null;
}

export interface Task {
  task_id: string;
  patient_id: string;
  title: string;
  status: 'open' | 'completed';
  due_date: string | null;
  note: string | null;
  workflow_run_id: string;
  created_at?: string;
  completed_at: string | null;
}

export interface RunSummary {
  demo_review_status: DemoReviewStatus;
  demo_review_item_count: number;
  run_id: string;
  patient_id: string;
  status: string;
  provider: string | null;
  decision: string | null;
  task_count: number;
  updated_at: string;
}

export interface Run {
  demo_review: DemoReview;
  run_id: string;
  patient_id: string;
  status: string;
  current_node: string | null;
  halt_reason: string | null;
  policy_status: string;
  rules_executed: boolean;
  as_of_utc: string;
  allowed_actions: string[];
  gate: {
    decision: string;
    blocking_fact_count: number;
    unavailable_reason: string | null;
    issues: unknown[];
  } | null;
  evidence: {
    verified_facts: {
      fact_id: string;
      document_id: string;
      field_name: string;
      normalized_value: string | null;
      unit: string | null;
      verification_status: string;
      evidence: EvidenceRef[];
    }[];
    observations: {
      observation_id: string;
      measure_type: string;
      value: string;
      unit: string;
      trust_level: string;
      measured_at: string;
      role?: string;
    }[];
    comparisons: {
      current_observation_id: string;
      baseline_observation_id: string | null;
      measure_type: string;
      unit: string;
      comparable: boolean;
      delta: string | null;
      incomparable_reason: string | null;
      trust_basis: string;
      current_value: string | null;
      baseline_value: string | null;
      evidence: EvidenceRef[];
    }[];
    exclusions: unknown[];
    no_current_reason: string | null;
  } | null;
  draft: {
    provider: string;
    model: string | null;
    execution_status: string;
    banner: string | null;
    dropped_claim_count?: number;
    claims: { text: string; evidence: EvidenceRef[] }[];
    uncertainties: string[];
    not_asserted: string[];
    disclaimer: string;
  } | null;
  approval: unknown;
  final_summary: string | null;
  tasks: Task[];
  events: {
    node: string;
    outcome: string;
    started_at: string;
    ended_at: string;
    detail: unknown;
    tools_called: string[];
  }[];
  errors: unknown[];
  review_flags: unknown[];
}

export interface FollowUp {
  workflow_run_id: string;
  final_summary: string;
  summary_source: string;
  provider: string;
  model: string | null;
  execution_status: string;
  decided_at: string;
  tasks: Task[];
}

export interface Decision {
  decision: 'approve' | 'edit' | 'reject';
  edited_summary?: string;
  reason?: string;
  create_follow_up_task?: boolean;
  task_title?: string;
  task_due_date?: string;
  task_note?: string;
}

export const workflow = {
  status: (t: string) => request<WorkflowStatus>(`${root}/status`, t),
  documents: (t: string, p?: string) =>
    request<{ items: DocumentMeta[] }>(
      `${root}/documents${p ? `?patient_id=${enc(p)}` : ''}`,
      t,
    ),
  readiness: (t: string, p: string) =>
    request<Readiness>(`${root}/patients/${enc(p)}/readiness`, t),
  runs: (t: string, p: string) =>
    request<{ items: RunSummary[] }>(`${root}/runs?patient_id=${enc(p)}`, t),
  run: (t: string, r: string) => request<Run>(`${root}/runs/${enc(r)}`, t),
  create: (
    t: string,
    patient_id: string,
    document_ids: string[],
    observation_ids: string[],
    key: string,
    provider: 'auto' | 'deterministic_fallback' | 'ollama' = 'auto',
  ) =>
    request<Run>(
      `${root}/runs`,
      t,
      post(
        {
          patient_id,
          document_ids,
          observation_ids,
          omission_document_ids: [],
          provider,
        },
        key,
      ),
    ),
  revalidate: (t: string, r: string) =>
    request<Run>(`${root}/runs/${enc(r)}/revalidate`, t, post({})),
  decision: (t: string, r: string, d: Decision) =>
    request<Run>(`${root}/runs/${enc(r)}/decision`, t, post(d)),
  tasks: (t: string, p?: string) =>
    request<{ items: Task[] }>(
      `${root}/tasks${p ? `?patient_id=${enc(p)}` : ''}`,
      t,
    ),
  complete: (t: string, id: string) =>
    request<{ task: Task }>(`${root}/tasks/${enc(id)}/complete`, t, post({})),
  followups: (t: string, p?: string) =>
    request<{ items: FollowUp[] }>(
      `${root}/follow-ups${p ? `?patient_id=${enc(p)}` : ''}`,
      t,
    ),
};
