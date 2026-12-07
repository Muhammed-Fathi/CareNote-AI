import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { DemoReviewPanel } from '../src/components/WorkflowPanel';
import type { DemoReview } from '../src/services/workflow';

afterEach(cleanup);

const base = {
  execution_status: 'not_executed',
  demo_only: true,
  general_runtime_rules_executed: false,
  review_items_persisted: false,
  evaluator: 'synthetic-fixture',
  not_executed_reason: 'review_rules_node_not_reached',
  denial_reason: null,
  policy: null,
  gate_evaluation_id: null,
  gate_input_fingerprint_sha256: null,
  bridge_input_fingerprint_sha256: null,
  input_identity_sha256: null,
  output_identity_sha256: null,
  history_window_days: 90,
  selected_observation_count: 0,
  eligible_history_observation_count: 0,
  scoped_observation_count: 0,
  active_fact_count: 0,
  items: [],
  counts_by_rule: {},
  exclusions: [],
} satisfies DemoReview;

describe('demo review status is independent from general policy', () => {
  it('renders executed zero explicitly and separates general runtime policy (P1-D)', () => {
    render(
      <DemoReviewPanel
        review={{
          ...base,
          execution_status: 'executed',
          counts_by_rule: { 'DR-005': 0 },
        }}
        observationIds={[]}
      />,
    );
    expect(screen.getByText('No demo review prompts triggered.')).toBeInTheDocument();
    expect(screen.getByText(/Actual review item count/)).toHaveTextContent('0');
    expect(screen.getByText('Synthetic Demonstration Rules')).toBeInTheDocument();
    expect(screen.getByText('General Runtime Clinical Policy')).toBeInTheDocument();
    expect(screen.getByText('Unapproved · Not Activated')).toBeInTheDocument();
  });

  it('renders not executed without implying zero findings', () => {
    render(<DemoReviewPanel review={base} observationIds={[]} />);
    expect(screen.getByText(/Demo review rules were not executed/)).toHaveTextContent(
      'review_rules_node_not_reached',
    );
    expect(screen.queryByText(/Actual review item count/)).not.toBeInTheDocument();
  });

  it('renders unavailable honestly', () => {
    render(
      <DemoReviewPanel
        review={{ ...base, execution_status: 'unavailable' }}
        observationIds={[]}
      />,
    );
    expect(screen.getByText(/Demo review result unavailable/)).toBeInTheDocument();
    expect(
      screen.queryByText(/No demo review prompts triggered/),
    ).not.toBeInTheDocument();
  });

  it('renders denial without a zero count', () => {
    render(
      <DemoReviewPanel
        review={{
          ...base,
          execution_status: 'denied',
          denial_reason: 'dr006_persistence_not_authorized',
        }}
        observationIds={[]}
      />,
    );
    expect(screen.getByText(/Demo review denied/)).toHaveTextContent(
      'dr006_persistence_not_authorized',
    );
    expect(screen.queryByText(/Actual review item count/)).not.toBeInTheDocument();
  });

  it('renders returned prompt, trust and references without inventing evidence', () => {
    const review: DemoReview = {
      ...base,
      execution_status: 'executed',
      items: [
        {
          display_order: 0,
          rule_id: 'DR-005',
          reason_code: 'change_exceeds_demo_parameter',
          workflow_hint: 'change_to_review',
          message: 'Systolic BP differs by 12 mmHg (self-reported).',
          trust_basis: 'self_reported',
          evidence: ['observation:example'],
          evidence_observation_ids: ['example'],
          stored_lineage_proved: false,
          policy_version: 'demo-policy-1.1.0',
          dedupe_key: 'fixture',
          demo_only: true,
        },
      ],
    };
    render(<DemoReviewPanel review={review} observationIds={['example']} />);
    expect(screen.getByText(/DR-005/)).toBeInTheDocument();
    expect(screen.getByText(/12 mmHg/)).toBeInTheDocument();
    expect(screen.getByText('self reported')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'observation:example' })).toHaveAttribute(
      'href',
      '#observation-example',
    );
  });
});
