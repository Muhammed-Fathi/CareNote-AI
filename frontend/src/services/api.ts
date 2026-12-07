/** Live API contracts implemented by the backend at the starting baseline. */

export interface User {
  id: string;
  username: string;
  display_name: string;
  role: 'doctor' | 'patient' | 'demo_admin';
  patient_id: string | null;
  timezone: string;
}

export interface Session {
  access_token: string;
  user: User;
  expires_at: string;
}

export interface Patient {
  id: string;
  display_name: string;
  external_ref: string;
  date_of_birth?: string | null;
  observation_count: number;
  document_count: number;
  open_review_item_count: number;
}

export interface Observation {
  id: string;
  measure_type: string;
  value: number;
  unit: string;
  measured_at: string;
  source: string;
  trust_level: string;
  validation: string;
  note?: string | null;
  verification?: { verified_by: string; verified_at: string } | null;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Timeline {
  patient_id: string;
  observations: Observation[];
  documents: Record<string, unknown>[];
  review_items: Record<string, unknown>[];
  tasks: Record<string, unknown>[];
}

export interface FactVerificationEvidence {
  decision?: 'verified' | 'corrected' | 'rejected';
  verified_by?: string;
  decided_at?: string;
  reason?: string | null;
  source_image_compared?: boolean;
}

export interface VerifyResult {
  fact?: Fact;
  verification?: FactVerificationEvidence;
  document_status?: string;
}

export interface Fact {
  fact_id: string;
  field_name: string;
  raw_text: string;
  normalized_value: string | null;
  unit: string | null;
  page_index?: number;
  char_start?: number | null;
  char_end?: number | null;
  quality_flags?: string[];
  confidence?: number | null;
  verification_status: string;
  requires_source_confirmation: boolean;
  verification?: FactVerificationEvidence | null;
  evidence: {
    page_index: number | null;
    char_start: number | null;
    char_end: number | null;
    raw_text: string | null;
    extractor: string | null;
  };
}

export interface Extraction {
  document_id: string;
  document_status: string;
  failure_code: string | null;
  facts: Fact[];
  attempts?: {
    path: string;
    succeeded: boolean;
    error_code: string | null;
    duration_ms: number;
    tool_version: string | null;
    created_at: string;
  }[];
  verification_issues: {
    issue_id: string;
    issue_type: string;
    reason_code?: string;
    message: string;
  }[];
}

export interface VerifyInput {
  fact_id: string;
  decision: 'verified' | 'corrected' | 'rejected';
  corrected_value?: string | undefined;
  corrected_unit?: string | undefined;
  reason?: string | undefined;
  source_image_compared: boolean;
  confirmed_value?: string | undefined;
  confirmed_unit?: string | undefined;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function request<T>(
  path: string,
  token?: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set('Accept', 'application/json');
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  let response: Response;
  try {
    response = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError(0, 'Could not reach the backend. Check that it is running.');
  }
  if (!response.ok) {
    if (response.status === 401 && token) {
      window.dispatchEvent(new Event('demo-session-expired'));
    }
    let detail = `Request failed (HTTP ${response.status}).`;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === 'object') {
        const b = body as {
          code?: string;
          detail?: unknown;
          details?: { reason?: string }[];
          error?: { message?: string; detail?: string; code?: string };
        };
        if (typeof b.detail === 'string') {
          detail = [
            b.code,
            b.detail,
            ...(b.details || []).map((d) => d.reason).filter(Boolean),
          ]
            .filter(Boolean)
            .join(': ');
        } else if (b.error) {
          detail =
            [b.error.code, b.error.message || b.error.detail]
              .filter(Boolean)
              .join(': ') || detail;
        }
      }
    } catch {
      /* retain HTTP status */
    }
    throw new ApiError(response.status, `${detail} (HTTP ${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

const id = (value: string) => encodeURIComponent(value);
const json = (body: unknown): RequestInit => ({
  method: 'POST',
  body: JSON.stringify(body),
});

export const api = {
  login: (username: string, password: string) =>
    request<Session>('/api/v1/auth/login', undefined, json({ username, password })),
  logout: (t: string) =>
    request<void>('/api/v1/auth/logout', t, { method: 'POST' }),
  patients: (t: string, cursor?: string) =>
    request<Page<Patient>>(
      `/api/v1/doctor/patients${cursor ? `?cursor=${id(cursor)}` : ''}`,
      t,
    ),
  timeline: (t: string, p: string) =>
    request<Timeline>(`/api/v1/doctor/patients/${id(p)}/timeline`, t),
  observations: (t: string, p: string, cursor?: string) =>
    request<Page<Observation>>(
      `/api/v1/doctor/patients/${id(p)}/observations${cursor ? `?cursor=${id(cursor)}` : ''}`,
      t,
    ),
  checkins: (t: string, cursor?: string) =>
    request<Page<Observation>>(
      `/api/v1/patient/check-ins${cursor ? `?cursor=${id(cursor)}` : ''}`,
      t,
    ),
  checkin: (
    t: string,
    body: {
      measured_at: string;
      measure_type: string;
      value: number;
      unit: string;
      note: string | null;
    },
  ) => request<Observation>('/api/v1/patient/check-ins', t, json(body)),
  upload: (t: string, file: File) => {
    const body = new FormData();
    body.append('file', file);
    return request<{
      document_id: string;
      status: string;
      duplicate_ignored: boolean;
    }>('/api/v1/documents/upload', t, { method: 'POST', body });
  },
  extraction: (t: string, documentId: string) =>
    request<Extraction>(`/api/v1/documents/${id(documentId)}/extraction`, t),
  text: (t: string, documentId: string) =>
    request<{
      source_truth_notice: string;
      pages: { page_index: number; text: string; extractor: string }[];
    }>(`/api/v1/documents/${id(documentId)}/text`, t),
  verify: (t: string, documentId: string, body: VerifyInput) =>
    request<VerifyResult>(`/api/v1/documents/${id(documentId)}/verify`, t, json(body)),
  file: async (t: string, documentId: string) => {
    const response = await fetch(`/api/v1/documents/${id(documentId)}/file`, {
      headers: { Authorization: `Bearer ${t}` },
    });
    if (!response.ok) {
      if (response.status === 401) {
        window.dispatchEvent(new Event('demo-session-expired'));
      }
      throw new ApiError(
        response.status,
        `Source file unavailable (HTTP ${response.status}).`,
      );
    }
    return response.blob();
  },
};
