import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App, FactReview } from '../src/app/App';
import {
  MeasurementChart,
  filterObservationsByRange,
} from '../src/components/MeasurementChart';
import type { Fact, Observation } from '../src/services/api';
import {
  describeDraftingOutcome,
  formatDisplayName,
  formatFactValueUnit,
  formatValueWithUnit,
} from '../src/utils/format';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('shows a disabled workflow API honestly using synthetic fetch fixtures', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn((path: string) =>
      Promise.resolve(
        path.endsWith('/status')
          ? new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 })
          : new Response(
              JSON.stringify(
                path.endsWith('/login')
                  ? {
                      access_token: 'fixture',
                      user: {
                        id: 'd',
                        username: 'demo_doctor',
                        display_name: 'Demo Doctor (Dr. Hana)',
                        role: 'doctor',
                        patient_id: null,
                        timezone: 'UTC',
                      },
                    }
                  : { items: [], next_cursor: null },
              ),
              { status: 200 },
            ),
      ),
    ),
  );
  const user = userEvent.setup();
  render(<App />);
  expect(
    screen.getAllByText(/Academic prototype • Synthetic data • Not for clinical use/i).length,
  ).toBeGreaterThan(0);
  await user.type(screen.getByLabelText('Username'), 'demo_doctor');
  await user.type(screen.getByLabelText('Password'), 'password123');
  await user.click(screen.getByRole('button', { name: /sign in/i }));
  await screen.findByText('Welcome back, Dr. Hana');
  expect(screen.queryByRole('button', { name: /check-in/i })).not.toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: /AI Follow-up/i }));
  expect(await screen.findByText(/Workflow API unavailable/)).toBeInTheDocument();
});

it('shows login authorization errors from server and supports password visibility toggle', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Invalid credentials' }), {
        status: 401,
      }),
    ),
  );
  const user = userEvent.setup();
  render(<App />);
  const passwordInput = screen.getByLabelText('Password');
  expect(passwordInput).toHaveAttribute('type', 'password');
  await user.click(screen.getByRole('button', { name: /show password/i }));
  expect(passwordInput).toHaveAttribute('type', 'text');
  await user.type(screen.getByLabelText('Username'), 'synthetic');
  await user.type(passwordInput, 'password123');
  await user.click(screen.getByRole('button', { name: /sign in/i }));
  await waitFor(() =>
    expect(screen.getByRole('alert')).toHaveTextContent('Invalid credentials (HTTP 401)'),
  );
});

describe('P6-R2 Enterprise Visual & Functional Regressions', () => {
  it('formats presentation display names without altering underlying identities', () => {
    expect(formatDisplayName('Demo Doctor (Dr. Hana)')).toBe('Dr. Hana');
    expect(formatDisplayName('Demo Doctor (Dr. Karim — no assignments)')).toBe('Dr. Karim');
    expect(formatDisplayName('Demo Patient A (Sara)')).toBe('Sara');
    expect(formatDisplayName('Demo Patient B (Omar)')).toBe('Omar');
    expect(formatDisplayName('Demo Patient C (Nour)')).toBe('Nour');
    expect(formatDisplayName('Demo Administrator')).toBe('Administrator');
    expect(formatDisplayName('Demo Doctor')).toBe('Demo Doctor');
  });

  it('resolves dashboard document-count discrepancy using doctor-scoped document endpoint and shows Unavailable when endpoint fails', async () => {
    let docsAvailable = true;
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url =
          typeof input === 'string'
            ? input
            : input instanceof URL
              ? input.href
              : input.url;
        if (url.endsWith('/api/v1/auth/login')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                access_token: 'fixture',
                user: {
                  id: 'd1',
                  username: 'demo_doctor',
                  display_name: 'Demo Doctor (Dr. Hana)',
                  role: 'doctor',
                  patient_id: null,
                  timezone: 'UTC',
                },
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: '11111111-1111-4111-8111-111111111111',
                    display_name: 'Demo Patient A (Sara)',
                    external_ref: 'DEMO-A-001',
                    observation_count: 6,
                    document_count: 0, // Backend P2 placeholder
                    open_review_item_count: 0,
                  },
                  {
                    id: '22222222-2222-4222-8222-222222222222',
                    display_name: 'Demo Patient B (Omar)',
                    external_ref: 'DEMO-B-001',
                    observation_count: 14,
                    document_count: 0, // Backend P2 placeholder
                    open_review_item_count: 0,
                  },
                  {
                    id: '33333333-3333-4333-8333-333333333333',
                    display_name: 'Demo Patient C (Nour)',
                    external_ref: 'DEMO-C-001',
                    observation_count: 1,
                    document_count: 0, // Backend P2 placeholder
                    open_review_item_count: 0,
                  },
                ],
                next_cursor: null,
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/demo/workflow/documents?patient_id=')) {
          if (!docsAvailable) {
            return Promise.resolve(
              new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 }),
            );
          }
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'doc-1',
                    patient_id: '11111111-1111-4111-8111-111111111111',
                    filename: 'report.pdf',
                    extraction_status: 'verified',
                    uploaded_at: '2026-11-01T08:00:00Z',
                  },
                ],
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      }),
    );

    const user = userEvent.setup();
    const { unmount } = render(<App />);
    await user.type(screen.getByLabelText('Username'), 'demo_doctor');
    await user.type(screen.getByLabelText('Password'), 'password123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    await screen.findByText('Welcome back, Dr. Hana');
    // Displays Sara, Omar, Nour rather than raw Demo Patient A/B/C
    expect(await screen.findByText('Sara')).toBeInTheDocument();
    expect(screen.getByText('Omar')).toBeInTheDocument();
    expect(screen.getByText('Nour')).toBeInTheDocument();

    // Authoritative document count is 3 (1 per patient), never the P2 placeholder 0
    await waitFor(() =>
      expect(screen.getByTestId('kpi-uploaded-documents')).toHaveTextContent('3'),
    );

    // Filter patients in the Patients directory
    await user.click(screen.getByRole('button', { name: 'Patients' }));
    const searchInput = screen.getByLabelText('Search loaded patients');
    await user.type(searchInput, 'Omar');
    expect(screen.getByText('Omar')).toBeInTheDocument();
    expect(screen.queryByText('Sara')).not.toBeInTheDocument();

    // When document endpoint is unavailable, displays "Unavailable" rather than a false 0
    unmount();
    docsAvailable = false;
    render(<App />);
    await user.type(screen.getByLabelText('Username'), 'demo_doctor');
    await user.type(screen.getByLabelText('Password'), 'password123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));
    await waitFor(() =>
      expect(screen.getByTestId('kpi-uploaded-documents')).toHaveTextContent('Unavailable'),
    );
  });

  it('renders MeasurementChart empty state, single-point state, multi-point signed delta, and date-range filtering anchored to latest recorded date', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<MeasurementChart rows={[]} />);
    expect(
      screen.getByText(/No recorded systolic blood pressure measurements in this window/i),
    ).toBeInTheDocument();

    const singleObs: Observation[] = [
      {
        id: 'obs-single',
        measure_type: 'glucose',
        value: 98,
        unit: 'mg/dL',
        measured_at: '2026-10-02T08:10:00Z',
        source: 'seed_fixture',
        trust_level: 'self_reported_validated',
        validation: 'ok',
      },
    ];
    rerender(<MeasurementChart rows={singleObs} />);
    expect(
      screen.getByText(/Single recorded measurement in this window \(98 mg\/dL/i),
    ).toBeInTheDocument();

    const bpSeries: Observation[] = [
      {
        id: 'bp-1',
        measure_type: 'systolic_bp',
        value: 138,
        unit: 'mmHg',
        measured_at: '2026-10-02T08:10:00Z',
        source: 'seed_fixture',
        trust_level: 'self_reported_validated',
        validation: 'ok',
      },
      {
        id: 'bp-2',
        measure_type: 'systolic_bp',
        value: 146,
        unit: 'mmHg',
        measured_at: '2026-10-20T08:20:00Z',
        source: 'seed_fixture',
        trust_level: 'self_reported_validated',
        validation: 'ok',
      },
      {
        id: 'bp-3',
        measure_type: 'systolic_bp',
        value: 158,
        unit: 'mmHg',
        measured_at: '2026-11-03T08:25:00Z',
        source: 'verified_document',
        trust_level: 'doctor_verified',
        validation: 'ok',
      },
    ];

    // Verify pure range helper anchors to latest recorded date (2026-11-03), not wall-clock
    expect(filterObservationsByRange(bpSeries, '7d').filtered).toHaveLength(1);
    expect(filterObservationsByRange(bpSeries, '30d').filtered).toHaveLength(2);
    expect(filterObservationsByRange(bpSeries, '90d').filtered).toHaveLength(3);
    expect(filterObservationsByRange(bpSeries, 'all').filtered).toHaveLength(3);

    rerender(<MeasurementChart rows={bpSeries} hasMore />);
    expect(screen.getAllByText('158 mmHg')).not.toHaveLength(0);
    expect(screen.getByText('+12 mmHg')).toBeInTheDocument();
    expect(screen.getByText(/Loaded page only/i)).toBeInTheDocument();

    // Filter to 7 days -> only latest point (158 mmHg on Nov 03) is within 7 days of Nov 03
    await user.click(screen.getByRole('button', { name: '7 days' }));
    expect(screen.getByText(/1 of 3 points/i)).toBeInTheDocument();

    // Switch back to 30 days -> 2 points (Oct 20 and Nov 03)
    await user.click(screen.getByRole('button', { name: '30 days' }));
    expect(screen.getByText(/2 of 3 points/i)).toBeInTheDocument();
  });

  it('P1-B: formats unit-only facts and numeric values without duplicating units (never mg/dL mg/dL)', () => {
    expect(formatFactValueUnit('unit', 'mg/dL', 'mg/dL')).toBe('mg/dL');
    expect(formatFactValueUnit('value', '104', 'mg/dL')).toBe('104 mg/dL');
    expect(formatFactValueUnit('value', '104 mg/dL', 'mg/dL')).toBe('104 mg/dL');
    expect(formatFactValueUnit('test_name', 'Fasting glucose', null)).toBe('Fasting glucose');
    expect(formatValueWithUnit(null, 'mg/dL')).toBe('Unavailable');
    expect(formatValueWithUnit('104', 'mg/dL')).toBe('104 mg/dL');

    const unitFact: Fact = {
      fact_id: 'fact-unit-1',
      field_name: 'unit',
      raw_text: 'mg/dL',
      normalized_value: 'mg/dL',
      unit: 'mg/dL',
      verification_status: 'verified',
      requires_source_confirmation: false,
      evidence: {
        page_index: 0,
        char_start: 10,
        char_end: 15,
        raw_text: 'mg/dL',
        extractor: 'pypdf',
      },
    };

    const { container } = render(
      <FactReview
        fact={unitFact}
        token="tok"
        documentId="doc-1"
        refresh={() => Promise.resolve()}
      />,
    );
    expect(container.textContent).not.toContain('mg/dL mg/dL');
    expect(screen.getByText('Measurement unit')).toBeInTheDocument();
  });

  it('P1-C: shows source confirmation warning only when pending, displays actual recorded decision, and shows source comparison completed only when explicitly supported by API evidence', () => {
    const pendingOcrFact: Fact = {
      fact_id: 'fact-ocr-1',
      field_name: 'value',
      raw_text: '104',
      normalized_value: '104',
      unit: 'mg/dL',
      verification_status: 'pending',
      requires_source_confirmation: true,
      evidence: {
        page_index: 0,
        char_start: 20,
        char_end: 23,
        raw_text: '104',
        extractor: 'tesseract',
      },
    };

    const { rerender } = render(
      <FactReview
        fact={pendingOcrFact}
        token="tok"
        documentId="doc-ocr"
        refresh={() => Promise.resolve()}
      />,
    );
    expect(
      screen.getByText(/Source confirmation required\. Open and compare the original file/i),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /record decision/i })).toBeInTheDocument();

    // Settled OCR fact without explicit source_image_compared evidence: must NOT infer source comparison completed
    rerender(
      <FactReview
        fact={{ ...pendingOcrFact, verification_status: 'verified' }}
        token="tok"
        documentId="doc-ocr"
        refresh={() => Promise.resolve()}
      />,
    );
    expect(
      screen.queryByText(/Source confirmation required\. Open and compare the original file/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /record decision/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Decision recorded:/i)).toHaveTextContent(
      'Decision recorded: verified',
    );
    expect(screen.queryByText(/source comparison completed/i)).not.toBeInTheDocument();

    // Rejected OCR fact with source_image_compared: false: displays actual decision without source comparison completed
    rerender(
      <FactReview
        fact={{
          ...pendingOcrFact,
          verification_status: 'rejected',
          verification: { decision: 'rejected', source_image_compared: false },
        }}
        token="tok"
        documentId="doc-ocr"
        refresh={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/Decision recorded:/i)).toHaveTextContent(
      'Decision recorded: rejected',
    );
    expect(screen.queryByText(/source comparison completed/i)).not.toBeInTheDocument();

    // Verified OCR fact with explicit API evidence source_image_compared: true: displays source comparison completed
    rerender(
      <FactReview
        fact={{
          ...pendingOcrFact,
          verification_status: 'verified',
          verification: { decision: 'verified', source_image_compared: true },
        }}
        token="tok"
        documentId="doc-ocr"
        refresh={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/Decision recorded:/i)).toHaveTextContent(
      'Decision recorded: verified · source comparison completed',
    );
  });

  it('P1-A: refreshes patient timeline, observations, and counts immediately after document fact verification', async () => {
    let verified = false;
    const initialObs: Observation = {
      id: 'obs-1',
      measure_type: 'glucose',
      value: 98,
      unit: 'mg/dL',
      measured_at: '2026-10-02T08:00:00Z',
      source: 'patient_checkin',
      trust_level: 'self_reported_validated',
      validation: 'ok',
    };
    const verifiedDocObs: Observation = {
      id: 'obs-2',
      measure_type: 'glucose',
      value: 104,
      unit: 'mg/dL',
      measured_at: '2026-11-02T09:00:00Z',
      source: 'verified_document',
      trust_level: 'doctor_verified',
      validation: 'ok',
    };

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url =
          typeof input === 'string'
            ? input
            : input instanceof URL
              ? input.href
              : input.url;
        if (url.endsWith('/api/v1/auth/login')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                access_token: 'fixture',
                user: {
                  id: 'd1',
                  username: 'demo_doctor',
                  display_name: 'Demo Doctor (Dr. Hana)',
                  role: 'doctor',
                  patient_id: null,
                  timezone: 'UTC',
                },
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-b/timeline')) {
          const list = verified ? [verifiedDocObs, initialObs] : [initialObs];
          return Promise.resolve(
            new Response(
              JSON.stringify({
                patient_id: 'p-b',
                observations: list,
                documents: [],
                review_items: [],
                tasks: [],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-b/observations')) {
          const list = verified ? [verifiedDocObs, initialObs] : [initialObs];
          return Promise.resolve(
            new Response(JSON.stringify({ items: list, next_cursor: null }), {
              status: 200,
            }),
          );
        }
        if (url.includes('/api/v1/doctor/patients')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'p-b',
                    display_name: 'Demo Patient B (Omar)',
                    external_ref: 'DEMO-B-001',
                    observation_count: verified ? 2 : 1,
                    document_count: 1,
                    open_review_item_count: 0,
                  },
                ],
                next_cursor: null,
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/demo/workflow/documents')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'doc-b',
                    patient_id: 'p-b',
                    filename: 'report_b_glucose.pdf',
                    extraction_status: verified ? 'verified' : 'extracted',
                    uploaded_at: '2026-11-02T09:00:00Z',
                    failure_code: null,
                    recovery_eligible: false,
                    recovered_from_document_id: null,
                  },
                ],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.endsWith('/api/v1/documents/doc-b/extraction')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                document_id: 'doc-b',
                document_status: verified ? 'verified' : 'extracted',
                failure_code: null,
                verification_issues: [],
                facts: [
                  {
                    fact_id: 'fact-b-val',
                    field_name: 'value',
                    raw_text: '104',
                    normalized_value: '104',
                    unit: 'mg/dL',
                    verification_status: verified ? 'verified' : 'pending',
                    requires_source_confirmation: false,
                    evidence: {
                      page_index: 0,
                      char_start: 10,
                      char_end: 13,
                      raw_text: '104',
                      extractor: 'pypdf',
                    },
                  },
                ],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.endsWith('/api/v1/documents/doc-b/verify') && init?.method === 'POST') {
          verified = true;
          return Promise.resolve(
            new Response(JSON.stringify({ document_status: 'verified' }), {
              status: 200,
            }),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      }),
    );

    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText('Username'), 'demo_doctor');
    await user.type(screen.getByLabelText('Password'), 'password123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    // Select Omar -> opens timeline with only 98 mg/dL initially
    const patientBtn = await screen.findByRole('button', { name: /Omar/i });
    await user.click(patientBtn);
    expect(await screen.findAllByText('98')).not.toHaveLength(0);
    expect(screen.queryByText('104')).not.toBeInTheDocument();

    // Navigate to Documents, open extraction, and verify the fact
    await user.click(screen.getByRole('button', { name: 'Documents' }));
    await user.click(await screen.findByRole('button', { name: /Review extraction/i }));
    await user.click(await screen.findByRole('button', { name: /Record decision/i }));
    await screen.findByText(/Decision recorded:/i);

    // Switch back to Patient Timeline without reloading the browser: 104 mg/dL is now present!
    await user.click(screen.getAllByRole('button', { name: 'Patient Timeline' })[0]!);
    expect(await screen.findAllByText('104')).not.toHaveLength(0);
    expect(screen.getByText(/2 observation\(s\)/i)).toBeInTheDocument();
  });

  it('P1-A: discards stale timeline/observations responses when switching patients rapidly', async () => {
    let resolveSlowPatientA: ((res: Response) => void) | undefined;

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url =
          typeof input === 'string'
            ? input
            : input instanceof URL
              ? input.href
              : input.url;
        if (url.endsWith('/api/v1/auth/login')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                access_token: 'fixture',
                user: {
                  id: 'd1',
                  username: 'demo_doctor',
                  display_name: 'Demo Doctor (Dr. Hana)',
                  role: 'doctor',
                  patient_id: null,
                  timezone: 'UTC',
                },
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-a/')) {
          return new Promise<Response>((resolve) => {
            resolveSlowPatientA = resolve;
          });
        }
        if (url.includes('/api/v1/doctor/patients/p-b/timeline')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                patient_id: 'p-b',
                observations: [
                  {
                    id: 'obs-b',
                    measure_type: 'glucose',
                    value: 112,
                    unit: 'mg/dL',
                    measured_at: '2026-11-05T08:00:00Z',
                    source: 'verified_document',
                    trust_level: 'doctor_verified',
                    validation: 'ok',
                  },
                ],
                documents: [],
                review_items: [],
                tasks: [],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-b/observations')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'obs-b',
                    measure_type: 'glucose',
                    value: 112,
                    unit: 'mg/dL',
                    measured_at: '2026-11-05T08:00:00Z',
                    source: 'verified_document',
                    trust_level: 'doctor_verified',
                    validation: 'ok',
                  },
                ],
                next_cursor: null,
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'p-a',
                    display_name: 'Demo Patient A (Sara)',
                    external_ref: 'DEMO-A-001',
                    observation_count: 1,
                    document_count: 1,
                    open_review_item_count: 0,
                  },
                  {
                    id: 'p-b',
                    display_name: 'Demo Patient B (Omar)',
                    external_ref: 'DEMO-B-001',
                    observation_count: 1,
                    document_count: 1,
                    open_review_item_count: 0,
                  },
                ],
                next_cursor: null,
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      }),
    );

    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText('Username'), 'demo_doctor');
    await user.type(screen.getByLabelText('Password'), 'password123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    // Select Sara (slow request starts), then switch to Omar (fast request resolves)
    await user.click(await screen.findByRole('button', { name: /Sara/i }));
    await user.selectOptions(screen.getByLabelText('Selected patient'), 'p-b');
    expect(await screen.findAllByText('112')).not.toHaveLength(0);

    // Resolve delayed Patient A response after Patient B is active
    resolveSlowPatientA?.(
      new Response(
        JSON.stringify({
          items: [
            {
              id: 'obs-a-stale',
              measure_type: 'glucose',
              value: 777,
              unit: 'mg/dL',
              measured_at: '2026-10-01T08:00:00Z',
              source: 'patient_checkin',
              trust_level: 'self_reported_validated',
              validation: 'ok',
            },
          ],
          next_cursor: null,
        }),
        { status: 200 },
      ),
    );

    expect(screen.queryByText('777')).not.toBeInTheDocument();
    expect(screen.getAllByText('112')).not.toHaveLength(0);
  });

  it('P1-A: guards moreObs() and morePatients() against duplicate in-flight calls and stale late responses across patient selection', async () => {
    let resolvePage2ObsA: ((res: Response) => void) | undefined;
    let resolvePage2Patients: ((res: Response) => void) | undefined;
    let obsPage2Calls = 0;
    let patientsPage2Calls = 0;

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url =
          typeof input === 'string'
            ? input
            : input instanceof URL
              ? input.href
              : input.url;
        if (url.endsWith('/api/v1/auth/login')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                access_token: 'fixture',
                user: {
                  id: 'd1',
                  username: 'demo_doctor',
                  display_name: 'Demo Doctor (Dr. Hana)',
                  role: 'doctor',
                  patient_id: null,
                  timezone: 'UTC',
                },
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-a/timeline')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                patient_id: 'p-a',
                observations: [
                  {
                    id: 'obs-a-1',
                    measure_type: 'glucose',
                    value: 95,
                    unit: 'mg/dL',
                    measured_at: '2026-10-02T08:00:00Z',
                    source: 'patient_checkin',
                    trust_level: 'self_reported_validated',
                    validation: 'ok',
                  },
                ],
                documents: [],
                review_items: [],
                tasks: [],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-a/observations?cursor=obs-cursor-a')) {
          obsPage2Calls += 1;
          return new Promise<Response>((resolve) => {
            resolvePage2ObsA = resolve;
          });
        }
        if (url.includes('/api/v1/doctor/patients/p-a/observations')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'obs-a-1',
                    measure_type: 'glucose',
                    value: 95,
                    unit: 'mg/dL',
                    measured_at: '2026-10-02T08:00:00Z',
                    source: 'patient_checkin',
                    trust_level: 'self_reported_validated',
                    validation: 'ok',
                  },
                ],
                next_cursor: 'obs-cursor-a',
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-b/timeline')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                patient_id: 'p-b',
                observations: [
                  {
                    id: 'obs-b-1',
                    measure_type: 'glucose',
                    value: 118,
                    unit: 'mg/dL',
                    measured_at: '2026-11-05T08:00:00Z',
                    source: 'verified_document',
                    trust_level: 'doctor_verified',
                    validation: 'ok',
                  },
                ],
                documents: [],
                review_items: [],
                tasks: [],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients/p-b/observations')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'obs-b-1',
                    measure_type: 'glucose',
                    value: 118,
                    unit: 'mg/dL',
                    measured_at: '2026-11-05T08:00:00Z',
                    source: 'verified_document',
                    trust_level: 'doctor_verified',
                    validation: 'ok',
                  },
                ],
                next_cursor: null,
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes('/api/v1/doctor/patients?cursor=pat-cursor-2')) {
          patientsPage2Calls += 1;
          return new Promise<Response>((resolve) => {
            resolvePage2Patients = resolve;
          });
        }
        if (url.includes('/api/v1/doctor/patients')) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    id: 'p-a',
                    display_name: 'Demo Patient A (Sara)',
                    external_ref: 'DEMO-A-001',
                    observation_count: 2,
                    document_count: 1,
                    open_review_item_count: 0,
                  },
                  {
                    id: 'p-b',
                    display_name: 'Demo Patient B (Omar)',
                    external_ref: 'DEMO-B-001',
                    observation_count: 1,
                    document_count: 1,
                    open_review_item_count: 0,
                  },
                ],
                next_cursor: 'pat-cursor-2',
              }),
              { status: 200 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      }),
    );

    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText('Username'), 'demo_doctor');
    await user.type(screen.getByLabelText('Password'), 'password123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    // Select Sara -> timeline opens with obs-a-1 (95 mg/dL) and Load more observations button
    await user.click(await screen.findByRole('button', { name: /Sara/i }));
    expect(await screen.findAllByText('95')).not.toHaveLength(0);

    // Trigger both moreObs() and morePatients() while on Sara, and attempt duplicate clicks
    const moreObsBtn = await screen.findByRole('button', { name: /Load more observations/i });
    const morePatientsBtn = screen.getByRole('button', { name: /Load more patients/i });
    await user.click(moreObsBtn);
    await user.click(moreObsBtn);
    await user.click(morePatientsBtn);
    await user.click(morePatientsBtn);
    expect(obsPage2Calls).toBe(1);
    expect(patientsPage2Calls).toBe(1);

    // Switch to Omar while both pagination requests from Sara's context are still in flight
    await user.selectOptions(screen.getByLabelText('Selected patient'), 'p-b');
    expect(await screen.findAllByText('118')).not.toHaveLength(0);

    // Resolve the late pagination responses after Omar is active
    resolvePage2ObsA?.(
      new Response(
        JSON.stringify({
          items: [
            {
              id: 'obs-a-2-late',
              measure_type: 'glucose',
              value: 888,
              unit: 'mg/dL',
              measured_at: '2026-09-15T08:00:00Z',
              source: 'patient_checkin',
              trust_level: 'self_reported_validated',
              validation: 'ok',
            },
          ],
          next_cursor: null,
        }),
        { status: 200 },
      ),
    );
    resolvePage2Patients?.(
      new Response(
        JSON.stringify({
          items: [
            {
              id: 'p-c-late',
              display_name: 'Stale Patient C',
              external_ref: 'DEMO-C-999',
              observation_count: 1,
              document_count: 0,
              open_review_item_count: 0,
            },
          ],
          next_cursor: null,
        }),
        { status: 200 },
      ),
    );

    // Neither Sara's late observation page (888) nor stale patient pagination populates Omar's view
    expect(screen.queryByText('888')).not.toBeInTheDocument();
    expect(screen.queryByText(/Stale Patient C/i)).not.toBeInTheDocument();
    expect(screen.getAllByText('118')).not.toHaveLength(0);
  });

  it('P1-E: classifies structured selection, free-text model, fallback, and blocked states honestly', () => {
    const structured = describeDraftingOutcome({
      provider: 'ollama',
      model: 'qwen2.5:3b-instruct',
      execution_status: 'model_ok',
      banner: 'Local model structured selection — deterministic evidence rendering.',
      dropped_claim_count: 0,
    });
    expect(structured.kind).toBe('structured_selection');
    expect(structured.tone).toBe('positive');
    expect(structured.badge).toBe('Local AI · Structured Selection');

    const fallbackNoModel = describeDraftingOutcome({
      provider: 'deterministic_fallback',
      model: null,
      execution_status: 'fallback_no_model',
      banner: 'Deterministic template draft — local model not used',
    });
    expect(fallbackNoModel.kind).toBe('fallback_no_model');
    expect(fallbackNoModel.tone).toBe('neutral');

    const fallbackDegraded = describeDraftingOutcome({
      provider: 'deterministic_fallback',
      model: null,
      execution_status: 'model_timeout',
      banner: 'Deterministic template draft — local model not used (model_timeout).',
    });
    expect(fallbackDegraded.kind).toBe('fallback_degraded');
    expect(fallbackDegraded.tone).toBe('warning');

    const blocked = describeDraftingOutcome(null, 'needs_verification');
    expect(blocked.kind).toBe('blocked_verification');
    expect(blocked.tone).toBe('warning');
  });
});
