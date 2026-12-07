/**
 * Formatting, presentation-layer terminology, unit-deduplication, and status
 * classification utilities for CareNote AI.
 *
 * All helpers are pure, deterministic functions over actual API responses.
 * Stored usernames, IDs, external_refs, and API payloads are never mutated.
 * Academic prototype • Synthetic data • Not for clinical use.
 */

export const MEASURE_LABELS: Record<string, string> = {
  systolic_bp: 'Systolic blood pressure',
  diastolic_bp: 'Diastolic blood pressure',
  heart_rate: 'Heart rate',
  glucose: 'Blood glucose',
};

export const MEASURE_UNITS: Record<string, string> = {
  systolic_bp: 'mmHg',
  diastolic_bp: 'mmHg',
  heart_rate: 'bpm',
  glucose: 'mg/dL',
};

export const CANONICAL_MEASURES = [
  'systolic_bp',
  'diastolic_bp',
  'heart_rate',
  'glucose',
] as const;

export type CanonicalMeasureType = (typeof CANONICAL_MEASURES)[number];

export const FIELD_LABELS: Record<string, string> = {
  report_date: 'Report date',
  test_name: 'Test name',
  value: 'Recorded value',
  unit: 'Measurement unit',
  reference_text: 'Reference range text',
};

export const SOURCE_LABELS: Record<string, string> = {
  patient_checkin: 'Patient check-in',
  verified_document: 'Verified lab document',
  seed_fixture: 'Recorded baseline',
};

/**
 * Presentation-only name formatter:
 * - "Demo Doctor (Dr. Hana)" -> "Dr. Hana"
 * - "Demo Doctor (Dr. Karim — no assignments)" -> "Dr. Karim"
 * - "Demo Patient A (Sara)" -> "Sara"
 * - "Demo Patient B (Omar)" -> "Omar"
 * - "Demo Patient C (Nour)" -> "Nour"
 * Preserves bare strings (e.g. "Demo Doctor" or "Demo Patient B" in unit test fixtures)
 * without inventing surnames or attributes.
 */
export function formatDisplayName(rawName: string | null | undefined): string {
  if (!rawName) return 'Unavailable';
  const trimmed = rawName.trim();
  if (!trimmed) return 'Unavailable';

  const parenMatch = /^Demo\s+(?:Doctor|Patient(?:\s+[A-Z0-9]+)?)\s*\(([^)]+)\)$/i.exec(
    trimmed,
  );
  if (parenMatch?.[1]) {
    const inner = parenMatch[1].split('—')[0]?.trim();
    return inner || parenMatch[1].trim();
  }

  if (/^Demo\s+Administrator$/i.test(trimmed)) {
    return 'Administrator';
  }

  return trimmed;
}

export function formatMeasureName(measureType: string): string {
  return MEASURE_LABELS[measureType] ?? measureType.replaceAll('_', ' ');
}

export function formatFieldName(fieldName: string): string {
  return FIELD_LABELS[fieldName] ?? fieldName.replaceAll('_', ' ');
}

export function formatSourceName(source: string): string {
  return SOURCE_LABELS[source] ?? source.replaceAll('_', ' ');
}

export function formatTrustLabel(trustLevel: string): string {
  if (trustLevel === 'doctor_verified') {
    return 'Doctor-verified';
  }
  if (trustLevel === 'self_reported_validated' || trustLevel === 'self_reported') {
    return 'Self-reported (format checked)';
  }
  return trustLevel.replaceAll('_', ' ');
}

/**
 * Prevents duplicate measurement units (P1-B), such as "mg/dL mg/dL" when
 * rendering unit-only extracted facts (`field_name === "unit"`) or values
 * whose text already ends with the unit token.
 */
export function formatFactValueUnit(
  fieldName: string,
  valueText: string | null | undefined,
  unit: string | null | undefined,
): string {
  const raw = (valueText ?? '').trim();
  const cleanUnit = (unit ?? '').trim();

  if (!raw) {
    return cleanUnit && fieldName === 'unit' ? cleanUnit : 'Unavailable';
  }
  if (!cleanUnit || fieldName === 'unit') {
    return raw;
  }
  const lowerRaw = raw.toLowerCase();
  const lowerUnit = cleanUnit.toLowerCase();
  if (
    lowerRaw === lowerUnit ||
    lowerRaw.endsWith(` ${lowerUnit}`) ||
    lowerRaw.endsWith(`· ${lowerUnit}`)
  ) {
    return raw;
  }
  return `${raw} ${cleanUnit}`;
}

/**
 * Formats a numeric or string value with its unit once, or returns
 * "Unavailable" without a trailing unit when the value is missing.
 */
export function formatValueWithUnit(
  value: string | number | null | undefined,
  unit: string | null | undefined,
): string {
  if (value === null || value === undefined || String(value).trim() === '') {
    return 'Unavailable';
  }
  const text = String(value).trim();
  const cleanUnit = (unit ?? '').trim();
  if (!cleanUnit) {
    return text;
  }
  if (text.toLowerCase().endsWith(cleanUnit.toLowerCase())) {
    return text;
  }
  return `${text} ${cleanUnit}`;
}

export function formatSignedDelta(
  delta: string | number | null | undefined,
  unit: string | null | undefined,
): string {
  if (delta === null || delta === undefined || String(delta).trim() === '') {
    return 'Unavailable';
  }
  const trimmed = String(delta).trim();
  const num = Number(trimmed);
  const signed =
    !Number.isNaN(num) && num > 0 && !trimmed.startsWith('+') ? `+${trimmed}` : trimmed;
  const cleanUnit = (unit ?? '').trim();
  return cleanUnit ? `${signed} ${cleanUnit}` : signed;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return 'Unavailable';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso;
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(parsed));
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return 'Unavailable';
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso.slice(0, 10);
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
  }).format(new Date(parsed));
}

export function shortId(id: string | null | undefined): string {
  if (!id) return '—';
  return id.length > 12 ? `${id.slice(0, 8)}…` : id;
}

export type DraftingVisualKind =
  | 'structured_selection'
  | 'free_text_model'
  | 'model_partial_drop'
  | 'fallback_no_model'
  | 'fallback_degraded'
  | 'blocked_verification'
  | 'failed';

export interface DraftingPresentation {
  kind: DraftingVisualKind;
  tone: 'positive' | 'info' | 'neutral' | 'warning' | 'danger';
  badge: string;
  headline: string;
  explanation: string;
}

/**
 * Classifies AI drafting status honestly (P1-E) from actual run & draft fields.
 * Never infers model success from a health probe and never treats structured
 * selection as a warning.
 */
export function describeDraftingOutcome(
  draft: {
    provider: string;
    model: string | null;
    execution_status: string;
    banner: string | null;
    dropped_claim_count?: number;
  } | null,
  runStatus?: string,
): DraftingPresentation {
  if (!draft) {
    if (runStatus === 'needs_verification') {
      return {
        kind: 'blocked_verification',
        tone: 'warning',
        badge: 'Blocked by Verification',
        headline: 'Summary generation paused until document review is complete',
        explanation:
          'At least one selected document has unverified facts or open review blockers. No summary is generated before verification passes.',
      };
    }
    return {
      kind: 'failed',
      tone: 'danger',
      badge: 'No Summary Produced',
      headline: 'Follow-up summary was not generated for this run',
      explanation:
        'The workflow halted before a grounded summary could be validated. No approval or follow-up task is implied.',
    };
  }

  if (draft.provider === 'ollama' && draft.execution_status === 'model_ok') {
    const isStructured =
      Boolean(draft.banner && draft.banner.toLowerCase().includes('structured selection'));
    const hasDropped =
      (draft.dropped_claim_count ?? 0) > 0 ||
      Boolean(draft.banner && draft.banner.toLowerCase().includes('removed'));

    if (hasDropped) {
      return {
        kind: 'model_partial_drop',
        tone: 'warning',
        badge: 'Local Model · Filtered',
        headline: draft.banner ?? 'Local model summary with ungrounded claims removed',
        explanation: `Generated by local model (${draft.model ?? 'ollama'}); deterministic grounding checks removed ungrounded claims before clinician review.`,
      };
    }

    if (isStructured) {
      return {
        kind: 'structured_selection',
        tone: 'positive',
        badge: 'Local AI · Structured Selection',
        headline:
          draft.banner ??
          'Local model structured selection — deterministic evidence rendering.',
        explanation: `Local model (${draft.model ?? 'ollama'}) selected and ordered admissible evidence-backed candidates; values, units, dates, and citations were rendered deterministically by the application.`,
      };
    }

    return {
      kind: 'free_text_model',
      tone: 'info',
      badge: 'Local AI · Grounded Summary',
      headline: draft.banner ?? 'Local model summary verified against evidence catalog',
      explanation: `Generated by local model (${draft.model ?? 'ollama'}) and validated against recorded measurements and verified document spans.`,
    };
  }

  if (draft.execution_status === 'fallback_no_model') {
    return {
      kind: 'fallback_no_model',
      tone: 'neutral',
      badge: 'Deterministic Template',
      headline: draft.banner ?? 'Deterministic template draft — local model not used',
      explanation:
        'Assembled directly from verified document facts and recorded measurement comparisons without invoking a local language model.',
    };
  }

  return {
    kind: 'fallback_degraded',
    tone: 'warning',
    badge: `Template Fallback · ${draft.execution_status.replaceAll('_', ' ')}`,
    headline:
      draft.banner ??
      `Deterministic template draft — local model degraded (${draft.execution_status})`,
    explanation:
      'Local model inference was unavailable, timed out, or failed schema/grounding checks. The workflow safely fell back to the deterministic evidence template.',
  };
}
