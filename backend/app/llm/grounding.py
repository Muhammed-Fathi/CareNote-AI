"""Deterministic evidence-reference, numeric, trust and content validation.

Every claim — whether returned by Ollama or emitted by the template provider —
is checked against the same catalog built strictly from ``DraftRequest``:

1. Evidence keys must resolve to supplied ``ProvenanceRef`` entries (opaque
   ``EV-xx`` handles, so a model never has to reproduce a UUID).
2. Every numeric token in a claim must appear in the cited evidence values,
   deltas, window width, or cited measurement/report date components.
3. Self-reported observations must be explicitly labelled ``(self-reported)``
   (or ``(includes self-reported values)`` when mixed with doctor-verified rows)
   and may never be called doctor-verified.
4. Reviewed prohibited-wording and patient-addressing patterns reject clinical
   interpretation, directional judgement, or instructions.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from app.agents.state import (
    ClaimCitation,
    ObservationRole,
    ProvenanceKind,
    ProvenanceRef,
    TrustBasis,
    TrustLevel,
    VerifiedFact,
    ViolationCode,
)
from app.core.enums import FactField
from app.llm.contracts import (
    FIELD_LABELS,
    MEASURE_LABELS,
    DraftClaimCandidate,
    DraftRequest,
)

_VOCABULARY_PATH = Path(__file__).with_name("prohibited_terms.json")
_NUMBER_TOKEN = re.compile(r"(?<![A-Za-z0-9_])[+-]?\d+(?:\.\d+)?(?![A-Za-z0-9_])")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _load_patterns() -> tuple[tuple[re.Pattern[str], ...], tuple[re.Pattern[str], ...]]:
    raw = json.loads(_VOCABULARY_PATH.read_text(encoding="utf-8"))
    patient = tuple(re.compile(p, re.IGNORECASE) for p in raw["patient_addressing"])
    prohibited = tuple(re.compile(p, re.IGNORECASE) for p in raw["prohibited_content"])
    return patient, prohibited


_PATIENT_PATTERNS, _PROHIBITED_PATTERNS = _load_patterns()


def normalize_number(token: str) -> str | None:
    """Context-free canonical decimal string (mirrors ``state._decimal_text``).

    Never uses ``Decimal.normalize()`` or ``format(value, 'f')``: both consult
    the ambient ``decimal`` context and could round or raise under a hostile
    caller-modified context.
    """
    try:
        value = Decimal(token)
    except (InvalidOperation, ValueError):
        return None
    sign, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int):
        return None
    raw = "".join(str(digit) for digit in digits)
    if exponent >= 0:
        int_part, frac_part = raw + "0" * exponent, ""
    else:
        cut = len(raw) + exponent
        if cut > 0:
            int_part, frac_part = raw[:cut], raw[cut:]
        else:
            int_part, frac_part = "0", "0" * (-cut) + raw
    int_part = int_part.lstrip("0") or "0"
    frac_part = frac_part.rstrip("0")
    rendered = int_part if not frac_part else f"{int_part}.{frac_part}"
    return f"-{rendered}" if sign and rendered != "0" else rendered


def _date_numbers(iso: str) -> set[str]:
    date_part = iso[:10]
    pieces = date_part.split("-")
    if len(pieces) != 3 or not all(piece.isdigit() for piece in pieces):
        return set()
    return {normalized for piece in pieces if (normalized := normalize_number(piece)) is not None}


def _text_numbers(text: str | None) -> set[str]:
    if not text:
        return set()
    found: set[str] = set()
    for match in _NUMBER_TOKEN.finditer(text):
        normalized = normalize_number(match.group(0))
        if normalized is not None:
            found.add(normalized)
    return found


@dataclass(frozen=True, slots=True)
class EvidenceEntry:
    """One opaque prompt handle bound to a real typed provenance reference."""

    key: str
    ref: ProvenanceRef
    description: str
    numbers: frozenset[str]
    trust_levels: frozenset[TrustLevel]
    self_reported: bool


@dataclass(slots=True)
class EvidenceCatalog:
    """Closed mapping of ``EV-xx`` handles to supplied evidence only."""

    entries: dict[str, EvidenceEntry] = field(default_factory=dict)
    fact_keys: dict[str, list[str]] = field(default_factory=dict)
    observation_keys: dict[str, str] = field(default_factory=dict)
    comparison_keys: dict[str, str] = field(default_factory=dict)

    @classmethod
    def build(cls, request: DraftRequest) -> EvidenceCatalog:
        catalog = cls()
        observations = {row.observation_id: row for row in request.observations}

        def add(
            *,
            ref: ProvenanceRef,
            description: str,
            numbers: set[str],
            trust_levels: set[TrustLevel],
        ) -> EvidenceEntry:
            key = f"EV-{len(catalog.entries) + 1:02d}"
            entry = EvidenceEntry(
                key=key,
                ref=ref,
                description=description,
                numbers=frozenset(numbers),
                trust_levels=frozenset(trust_levels),
                self_reported=TrustLevel.SELF_REPORTED_VALIDATED in trust_levels,
            )
            catalog.entries[key] = entry
            return entry

        for fact in request.verified_facts:
            refs = fact.evidence or [
                ProvenanceRef(kind=ProvenanceKind.DOCUMENT_SPAN, document_id=fact.document_id)
            ]
            numbers = _text_numbers(fact.normalized_value) | _text_numbers(fact.unit)
            if fact.field_name == "report_date" and fact.normalized_value:
                numbers |= _date_numbers(fact.normalized_value)
            for ref in refs[:2]:
                entry = add(
                    ref=ref,
                    description=(
                        f"verified document fact fact_id={fact.fact_id} field={fact.field_name} "
                        f"value={fact.normalized_value!r} unit={fact.unit!r} "
                        f"document={fact.document_id}"
                    ),
                    numbers=set(numbers),
                    trust_levels={TrustLevel.DOCTOR_VERIFIED},
                )
                catalog.fact_keys.setdefault(fact.fact_id, []).append(entry.key)

        for row in request.observations:
            trusts = {row.trust_level}
            ref = ProvenanceRef(kind=ProvenanceKind.OBSERVATION, observation_id=row.observation_id)
            entry = add(
                ref=ref,
                description=(
                    f"observation role={row.role.value} measure={row.measure_type.value} "
                    f"value={row.value} unit={row.unit.value} measured_at={row.measured_at} "
                    f"trust={row.trust_level.value} source={row.source.value}"
                ),
                numbers={normalize_number(str(row.value)) or str(row.value)}
                | _date_numbers(row.measured_at),
                trust_levels=trusts,
            )
            catalog.observation_keys[row.observation_id] = entry.key

        for comp in request.comparisons:
            current = observations[comp.current_observation_id]
            baseline = (
                observations[comp.baseline_observation_id]
                if comp.baseline_observation_id is not None
                else None
            )
            trusts = {current.trust_level}
            if baseline is not None:
                trusts.add(baseline.trust_level)
            numbers = _date_numbers(current.measured_at) | {
                normalize_number(str(current.value)) or str(current.value),
                "365",
            }
            if baseline is not None:
                numbers |= _date_numbers(baseline.measured_at)
                numbers.add(normalize_number(str(baseline.value)) or str(baseline.value))
            if comp.delta is not None:
                # Sign-preserving only: a negative delta may never be restated
                # without its '-' sign, and '+12' normalizes to '12'.
                delta_signed = normalize_number(str(comp.delta))
                if delta_signed is not None:
                    numbers.add(delta_signed)
            refs: list[ProvenanceRef] = [
                ProvenanceRef(
                    kind=ProvenanceKind.OBSERVATION,
                    observation_id=comp.current_observation_id,
                )
            ]
            if comp.baseline_observation_id is not None:
                refs.append(
                    ProvenanceRef(
                        kind=ProvenanceKind.OBSERVATION,
                        observation_id=comp.baseline_observation_id,
                    )
                )
            entry = add(
                ref=refs[0],
                description=(
                    f"comparison current_observation_id={comp.current_observation_id} "
                    f"measure={comp.measure_type.value} unit={comp.unit.value} "
                    f"current={current.value} at {current.measured_at} "
                    f"baseline={(str(baseline.value) + ' at ' + baseline.measured_at) if baseline else 'none'} "
                    f"comparable={comp.comparable} delta={comp.delta} "
                    f"incomparable_reason={comp.incomparable_reason} "
                    f"trust_basis={comp.trust_basis.value} window_days=365 "
                    f"evidence_observation_ids={[r.observation_id for r in refs]}"
                ),
                numbers=numbers,
                trust_levels=trusts,
            )
            catalog.comparison_keys[comp.current_observation_id] = entry.key
        return catalog

    def refs_for_keys(self, keys: list[str], request: DraftRequest) -> list[ProvenanceRef]:
        """Resolve cited keys, expanding comparison and verified-document handles."""
        refs: list[ProvenanceRef] = []
        comparisons_by_current = {comp.current_observation_id: comp for comp in request.comparisons}
        observations_by_id = {row.observation_id: row for row in request.observations}
        facts_by_id = {fact.fact_id: fact for fact in request.verified_facts}
        seen: set[str] = set()
        for key in keys:
            entry = self.entries.get(key)
            if entry is None:
                continue
            candidates = [entry.ref]
            if (
                key in self.comparison_keys.values()
                and entry.ref.kind is ProvenanceKind.OBSERVATION
                and entry.ref.observation_id
            ):
                comp = comparisons_by_current.get(entry.ref.observation_id)
                if comp is not None and comp.baseline_observation_id is not None:
                    candidates.append(
                        ProvenanceRef(
                            kind=ProvenanceKind.OBSERVATION,
                            observation_id=comp.baseline_observation_id,
                        )
                    )
            for obs_ref in list(candidates):
                if obs_ref.kind is ProvenanceKind.OBSERVATION and obs_ref.observation_id:
                    obs = observations_by_id.get(obs_ref.observation_id)
                    if obs is not None and obs.source_fact_id:
                        fact = facts_by_id.get(obs.source_fact_id)
                        if fact is not None and fact.evidence:
                            candidates.extend(fact.evidence[:1])
                        elif obs.source_document_id:
                            candidates.append(
                                ProvenanceRef(
                                    kind=ProvenanceKind.DOCUMENT_SPAN,
                                    document_id=obs.source_document_id,
                                )
                            )
            for ref in candidates:
                serialized = ref.model_dump_json()
                if serialized not in seen:
                    seen.add(serialized)
                    refs.append(ref)
        return refs[:6]


@dataclass(frozen=True, slots=True)
class ClaimValidationResult:
    accepted: list[ClaimCitation]
    dropped_count: int
    violation_codes: tuple[ViolationCode, ...]


def content_violations(text: str) -> set[ViolationCode]:
    """Return content/addressing violations for a single prose string."""
    codes: set[ViolationCode] = set()
    if any(pattern.search(text) for pattern in _PATIENT_PATTERNS):
        codes.add(ViolationCode.PATIENT_ADDRESSING)
    if any(pattern.search(text) for pattern in _PROHIBITED_PATTERNS):
        codes.add(ViolationCode.PROHIBITED_CONTENT)
    return codes


def validate_model_claims(
    raw_claims: object,
    *,
    request: DraftRequest,
    catalog: EvidenceCatalog,
) -> ClaimValidationResult:
    """Validate raw ``[{text, evidence_keys}]`` items against the closed catalog."""
    violations: set[ViolationCode] = set()
    accepted: list[ClaimCitation] = []
    dropped = 0
    if not isinstance(raw_claims, list):
        return ClaimValidationResult([], 0, (ViolationCode.SCHEMA_INVALID,))

    for item in raw_claims[: request.max_claims + 10]:
        if len(accepted) >= request.max_claims:
            break
        if not isinstance(item, dict):
            dropped += 1
            violations.add(ViolationCode.SCHEMA_INVALID)
            continue
        text = item.get("text")
        keys = item.get("evidence_keys")
        if (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > 400
            or not isinstance(keys, list)
            or not 1 <= len(keys) <= 6
            or any(not isinstance(key, str) for key in keys)
        ):
            dropped += 1
            violations.add(ViolationCode.SCHEMA_INVALID)
            continue
        cleaned = " ".join(text.split())
        unknown = [key for key in keys if key not in catalog.entries]
        if unknown or len(set(keys)) != len(keys):
            dropped += 1
            violations.add(ViolationCode.UNSUPPORTED_EVIDENCE)
            continue
        cited = [catalog.entries[key] for key in keys]
        allowed_numbers: set[str] = set()
        trusts: set[TrustLevel] = set()
        for entry in cited:
            allowed_numbers |= set(entry.numbers)
            trusts |= set(entry.trust_levels)

        claim_numbers = _text_numbers(cleaned)
        if not claim_numbers <= allowed_numbers:
            dropped += 1
            violations.add(ViolationCode.UNGROUNDED_NUMBER)
            continue

        content_codes = content_violations(cleaned)
        if content_codes:
            dropped += 1
            violations |= content_codes
            continue

        lowered = cleaned.lower()
        if TrustLevel.SELF_REPORTED_VALIDATED in trusts:
            has_label = (
                "(self-reported)" in lowered
                if trusts == {TrustLevel.SELF_REPORTED_VALIDATED}
                else ("includes self-reported" in lowered or "(self-reported)" in lowered)
            )
            if not has_label or "doctor-verified" in lowered or "doctor verified" in lowered:
                dropped += 1
                violations.add(ViolationCode.PROHIBITED_CONTENT)
                continue
        elif "self-reported" in lowered:
            dropped += 1
            violations.add(ViolationCode.PROHIBITED_CONTENT)
            continue

        refs = catalog.refs_for_keys(keys, request)
        if not refs:
            dropped += 1
            violations.add(ViolationCode.UNSUPPORTED_EVIDENCE)
            continue
        accepted.append(ClaimCitation(text=cleaned, evidence=refs))

    return ClaimValidationResult(
        accepted=accepted,
        dropped_count=dropped,
        violation_codes=tuple(sorted(violations, key=lambda code: code.value)),
    )


def _signed_delta_text(delta: object) -> str:
    value = delta if isinstance(delta, Decimal) else Decimal(str(delta))
    normalized = normalize_number(str(value))
    if normalized is None:
        raise ValueError("non-finite comparison delta")
    if value > 0:
        return f"+{normalized}"
    return normalized


def _trust_suffix(basis: TrustBasis) -> str:
    if basis is TrustBasis.SELF_REPORTED:
        return " (self-reported)"
    if basis is TrustBasis.MIXED:
        return " (includes self-reported values)"
    return " (doctor-verified)"


@dataclass(frozen=True, slots=True)
class CandidateCatalog:
    """Bounded collection of admissible claim candidates built from typed evidence."""

    candidates: dict[str, DraftClaimCandidate]
    ordered_ids: tuple[str, ...]
    required_ids: tuple[str, ...]
    default_uncertainties: tuple[str, ...]

    @classmethod
    def build(
        cls, request: DraftRequest, catalog: EvidenceCatalog | None = None
    ) -> CandidateCatalog:
        if catalog is None:
            catalog = EvidenceCatalog.build(request)
        candidates: dict[str, DraftClaimCandidate] = {}
        ordered_ids: list[str] = []
        required_ids: list[str] = []
        uncertainties: list[str] = []
        observations = {row.observation_id: row for row in request.observations}

        def add_candidate(
            *,
            kind: Literal[
                "comparison_comparable",
                "comparison_no_baseline",
                "verified_document_only",
                "verified_document_mapped",
                "observation_uncompared",
            ],
            summary_descriptor: str,
            rendered_text: str,
            evidence_keys: list[str],
            trust_basis: TrustBasis,
            required_for_coverage: bool = True,
            uncertainty_note: str | None = None,
        ) -> None:
            if len(ordered_ids) >= min(request.max_claims, 20):
                return
            cid = f"CL-{len(ordered_ids) + 1:02d}"
            deduped_keys = list(dict.fromkeys(evidence_keys))[:6]
            refs = catalog.refs_for_keys(deduped_keys, request)
            if not refs:
                return
            candidate = DraftClaimCandidate(
                candidate_id=cid,
                kind=kind,
                summary_descriptor=summary_descriptor[:240],
                rendered_text=rendered_text,
                evidence_keys=deduped_keys,
                evidence=refs,
                trust_basis=trust_basis,
                required_for_coverage=required_for_coverage,
                uncertainty_note=uncertainty_note,
            )
            candidates[cid] = candidate
            ordered_ids.append(cid)
            if required_for_coverage:
                required_ids.append(cid)
            if uncertainty_note and uncertainty_note not in uncertainties:
                uncertainties.append(uncertainty_note)

        for comp in request.comparisons:
            key = catalog.comparison_keys[comp.current_observation_id]
            current = observations[comp.current_observation_id]
            label = MEASURE_LABELS[comp.measure_type.value]
            suffix = _trust_suffix(comp.trust_basis)
            if comp.comparable and comp.baseline_observation_id and comp.delta is not None:
                baseline = observations[comp.baseline_observation_id]
                cur_val = normalize_number(str(current.value))
                base_val = normalize_number(str(baseline.value))
                delta_str = _signed_delta_text(comp.delta)
                text = (
                    f"{label}: {base_val} {comp.unit.value} "
                    f"on {baseline.measured_at[:10]} and "
                    f"{cur_val} {comp.unit.value} "
                    f"on {current.measured_at[:10]}; signed difference "
                    f"{delta_str} {comp.unit.value}{suffix}."
                )
                descriptor = (
                    f"comparison ({key}) measure={comp.measure_type.value} "
                    f"baseline={base_val} {comp.unit.value}@{baseline.measured_at[:10]} "
                    f"current={cur_val} {comp.unit.value}@{current.measured_at[:10]} "
                    f"delta={delta_str} {comp.unit.value} trust={comp.trust_basis.value}"
                )
                add_candidate(
                    kind="comparison_comparable",
                    summary_descriptor=descriptor,
                    rendered_text=text,
                    evidence_keys=[key],
                    trust_basis=comp.trust_basis,
                    required_for_coverage=True,
                )
            else:
                cur_val = normalize_number(str(current.value))
                text = (
                    f"{label}: {cur_val} {comp.unit.value} "
                    f"recorded on {current.measured_at[:10]}; no prior recorded value "
                    f"inside the 365-day comparison window{suffix}."
                )
                unc = f"No prior {label} value inside the 365-day comparison window."
                descriptor = (
                    f"comparison_no_baseline ({key}) measure={comp.measure_type.value} "
                    f"current={cur_val} {comp.unit.value}@{current.measured_at[:10]} "
                    f"reason=no_baseline_365d trust={comp.trust_basis.value}"
                )
                add_candidate(
                    kind="comparison_no_baseline",
                    summary_descriptor=descriptor,
                    rendered_text=text,
                    evidence_keys=[key],
                    trust_basis=comp.trust_basis,
                    required_for_coverage=True,
                    uncertainty_note=unc,
                )

        mapped_fact_ids = {
            row.source_fact_id for row in request.observations if row.source_fact_id is not None
        }
        by_document: dict[str, list[VerifiedFact]] = {}
        for fact in request.verified_facts:
            by_document.setdefault(fact.document_id, []).append(fact)

        for document_id, facts in by_document.items():
            by_field: dict[FactField, list[VerifiedFact]] = {}
            for fact in facts:
                by_field.setdefault(fact.field_name, []).append(fact)
            value_facts = by_field.get(FactField.VALUE, [])
            if not value_facts:
                continue
            value_fact = value_facts[0]
            name_fact = (by_field.get(FactField.TEST_NAME) or [None])[0]
            date_fact = (by_field.get(FactField.REPORT_DATE) or [None])[0]
            unit_fact = (by_field.get(FactField.UNIT) or [None])[0]

            test_label = "test"
            if name_fact is not None and name_fact.normalized_value:
                candidate_name = " ".join(name_fact.normalized_value.split())[:60]
                if not content_violations(candidate_name):
                    test_label = candidate_name
            unit_text = value_fact.unit or (unit_fact.normalized_value if unit_fact else None)
            value_text = value_fact.normalized_value or ""
            value_with_unit = f"{value_text} {unit_text}".strip()
            date_text = ""
            date_token = "unspecified"
            if (
                date_fact is not None
                and date_fact.normalized_value
                and _ISO_DATE.fullmatch(date_fact.normalized_value)
            ):
                date_text = f" on {date_fact.normalized_value}"
                date_token = date_fact.normalized_value

            mapped = value_fact.fact_id in mapped_fact_ids
            unc_note: str | None = None
            if mapped:
                ending = "; mapped to a doctor-verified observation."
                mapping_token = "mapped_observation"
            else:
                ending = (
                    " (doctor-verified document value; not mapped to an observation "
                    "and not compared)."
                )
                mapping_token = "document_only"
                unc_note = (
                    f"Selected document {test_label} value stays document-only under the "
                    "closed observation mapping."
                )
            keys: list[str] = []
            for fact in (value_fact, name_fact, date_fact, unit_fact):
                if fact is not None:
                    keys.extend(catalog.fact_keys.get(fact.fact_id, [])[:1])
            deduped_keys = list(dict.fromkeys(keys))[:6]
            text = f"Selected document {test_label}: {value_with_unit}{date_text}{ending}"
            descriptor = (
                f"document_value ({','.join(deduped_keys)}) document={document_id[:8]} "
                f"test={test_label!r} value={value_with_unit!r} date={date_token} "
                f"status={mapping_token} trust=doctor_verified"
            )
            add_candidate(
                kind="document_value",
                summary_descriptor=descriptor,
                rendered_text=text,
                evidence_keys=deduped_keys,
                trust_basis=TrustBasis.DOCTOR_VERIFIED,
                required_for_coverage=True,
                uncertainty_note=unc_note,
            )

        compared_currents = {comp.current_observation_id for comp in request.comparisons}
        if not ordered_ids:
            for row in request.observations:
                if (
                    row.role is ObservationRole.SELECTED_CURRENT
                    and row.observation_id not in compared_currents
                ):
                    label = MEASURE_LABELS[row.measure_type.value]
                    basis = (
                        TrustBasis.SELF_REPORTED
                        if row.trust_level.value == "self_reported_validated"
                        else TrustBasis.DOCTOR_VERIFIED
                    )
                    key = catalog.observation_keys[row.observation_id]
                    val_str = normalize_number(str(row.value))
                    text = (
                        f"{label}: {val_str} {row.unit.value} "
                        f"recorded on {row.measured_at[:10]}{_trust_suffix(basis)}."
                    )
                    descriptor = (
                        f"observation_current ({key}) measure={row.measure_type.value} "
                        f"value={val_str} {row.unit.value}@{row.measured_at[:10]} "
                        f"trust={basis.value}"
                    )
                    add_candidate(
                        kind="observation_current",
                        summary_descriptor=descriptor,
                        rendered_text=text,
                        evidence_keys=[key],
                        trust_basis=basis,
                        required_for_coverage=True,
                    )
            for fact in request.verified_facts:
                if len(ordered_ids) >= 1:
                    break
                if fact.field_name is FactField.VALUE:
                    continue
                value_text = " ".join((fact.normalized_value or "").split())[:80]
                if not value_text or content_violations(value_text):
                    continue
                keys = catalog.fact_keys.get(fact.fact_id, [])[:1]
                text = (
                    f"Selected document {FIELD_LABELS[fact.field_name.value]}: "
                    f"{value_text} (doctor-verified document fact)."
                )
                descriptor = (
                    f"document_fact ({','.join(keys)}) field={fact.field_name.value} "
                    f"value={value_text!r} trust=doctor_verified"
                )
                add_candidate(
                    kind="document_fact",
                    summary_descriptor=descriptor,
                    rendered_text=text,
                    evidence_keys=keys,
                    trust_basis=TrustBasis.DOCTOR_VERIFIED,
                    required_for_coverage=True,
                )

        if request.exclusions_count:
            excl_note = (
                f"{request.exclusions_count} historical observation row(s) excluded by "
                "deterministic source/admissibility checks."
            )
            if excl_note not in uncertainties:
                uncertainties.append(excl_note)

        return cls(
            candidates=candidates,
            ordered_ids=tuple(ordered_ids),
            required_ids=tuple(required_ids),
            default_uncertainties=tuple(uncertainties),
        )


def validate_structured_selection(
    parsed: object,
    *,
    request: DraftRequest,
    catalog: EvidenceCatalog | None = None,
    candidates: CandidateCatalog,
) -> ClaimValidationResult:
    """Validate a model-selected ``selected_candidate_ids`` payload against ``candidates``.

    Enforces:
    1. ``selected_candidate_ids`` (or a direct list of ``CL-xx`` IDs) must be non-empty.
    2. No unknown, invented, or duplicate candidate identifiers are permitted.
    3. Every required candidate in ``candidates.required_ids`` (within ``request.max_claims``)
       must be included so the model cannot omit material verified evidence or
       no-baseline comparisons; the model's ordering and grouping decisions are
       preserved verbatim.
    4. Every rendered candidate claim still passes ``validate_model_claims``
       (evidence ref resolution, numeric grounding, trust suffix, and prohibited
       content checks).
    """
    if catalog is None:
        catalog = EvidenceCatalog.build(request)
    if isinstance(parsed, dict):
        raw_ids = parsed.get("selected_candidate_ids")
    elif isinstance(parsed, list):
        raw_ids = parsed
    else:
        return ClaimValidationResult([], 0, (ViolationCode.SCHEMA_INVALID,))
    if not isinstance(raw_ids, list) or not raw_ids:
        return ClaimValidationResult([], 0, (ViolationCode.SCHEMA_INVALID,))
    if len(raw_ids) > max(len(candidates.ordered_ids), request.max_claims):
        return ClaimValidationResult(
            [], len(raw_ids), (ViolationCode.SCHEMA_INVALID, ViolationCode.UNSUPPORTED_EVIDENCE)
        )

    cleaned_ids: list[str] = []
    seen: set[str] = set()
    for item in raw_ids:
        if not isinstance(item, str) or not item.strip():
            return ClaimValidationResult([], 1, (ViolationCode.SCHEMA_INVALID,))
        cid = item.strip()
        if cid not in candidates.candidates or cid in seen:
            return ClaimValidationResult([], 1, (ViolationCode.UNSUPPORTED_EVIDENCE,))
        seen.add(cid)
        cleaned_ids.append(cid)

    required_set = set(candidates.required_ids[: request.max_claims])
    if not required_set <= seen:
        return ClaimValidationResult([], 1, (ViolationCode.UNSUPPORTED_EVIDENCE,))

    raw_claims = [
        {
            "text": candidates.candidates[cid].rendered_text,
            "evidence_keys": list(candidates.candidates[cid].evidence_keys),
        }
        for cid in cleaned_ids[: request.max_claims]
    ]
    return validate_model_claims(raw_claims, request=request, catalog=catalog)


__all__ = [
    "CandidateCatalog",
    "ClaimValidationResult",
    "EvidenceCatalog",
    "EvidenceEntry",
    "content_violations",
    "normalize_number",
    "validate_model_claims",
    "validate_structured_selection",
]
