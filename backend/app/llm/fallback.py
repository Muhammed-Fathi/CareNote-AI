"""Deterministic template drafting — honest offline fallback (``LLM_ADAPTER`` §2.2).

Works with no model installed. Every sentence is assembled from exact typed
values and then passed through the **same** grounding validator as model output;
a template claim that could not pass its own validator fails closed rather than
being displayed. No cross-sentence synthesis or clinical interpretation.
"""

from __future__ import annotations

import re
from typing import Literal

from app.agents.state import (
    DEMO_NOTICE,
    DraftExecutionStatus,
    DraftProvider,
    DraftSummary,
    ObservationRole,
    TrustBasis,
    ValidationDetail,
    ValidationOutcome,
    VerifiedFact,
    ViolationCode,
)
from app.core.enums import FactField
from app.llm.contracts import (
    FALLBACK_BANNER,
    FIELD_LABELS,
    MEASURE_LABELS,
    NOT_ASSERTED_DEFAULT,
    DraftOutcome,
    DraftRequest,
)
from app.llm.grounding import (
    EvidenceCatalog,
    content_violations,
    normalize_number,
    validate_model_claims,
)

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

FallbackStatus = Literal[
    "fallback_no_model", "model_unavailable", "model_timeout", "model_invalid_schema"
]


def _signed(delta: object) -> str:
    from decimal import Decimal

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


class DeterministicFallbackProvider:
    """Template-only provider. ``model`` is always ``None`` and never ``model_ok``."""

    name: Literal["deterministic_fallback"] = "deterministic_fallback"

    def draft(  # type: ignore[override]
        self,
        request: DraftRequest,
        *,
        draft_id: str,
        created_at: str,
        execution_status: FallbackStatus = "fallback_no_model",
        latency_ms: int | None = None,
        attempt_index: int = 1,
        prior_violations: tuple[ViolationCode, ...] = (),
        banner: str | None = None,
    ) -> DraftOutcome:
        catalog = EvidenceCatalog.build(request)
        raw_claims: list[dict[str, object]] = []
        uncertainties: list[str] = []
        observations = {row.observation_id: row for row in request.observations}

        for comp in request.comparisons:
            key = catalog.comparison_keys[comp.current_observation_id]
            current = observations[comp.current_observation_id]
            label = MEASURE_LABELS[comp.measure_type.value]
            suffix = _trust_suffix(comp.trust_basis)
            if comp.comparable and comp.baseline_observation_id and comp.delta is not None:
                baseline = observations[comp.baseline_observation_id]
                text = (
                    f"{label}: {normalize_number(str(baseline.value))} {comp.unit.value} "
                    f"on {baseline.measured_at[:10]} and "
                    f"{normalize_number(str(current.value))} {comp.unit.value} "
                    f"on {current.measured_at[:10]}; signed difference "
                    f"{_signed(comp.delta)} {comp.unit.value}{suffix}."
                )
            else:
                text = (
                    f"{label}: {normalize_number(str(current.value))} {comp.unit.value} "
                    f"recorded on {current.measured_at[:10]}; no prior recorded value "
                    f"inside the 365-day comparison window{suffix}."
                )
                uncertainties.append(
                    f"No prior {label} value inside the 365-day comparison window."
                )
            raw_claims.append({"text": text, "evidence_keys": [key]})

        mapped_fact_ids = {
            row.source_fact_id for row in request.observations if row.source_fact_id is not None
        }
        by_document: dict[str, list[VerifiedFact]] = {}
        for fact in request.verified_facts:
            by_document.setdefault(fact.document_id, []).append(fact)

        for document_id, facts in by_document.items():
            del document_id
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
            if (
                date_fact is not None
                and date_fact.normalized_value
                and _ISO_DATE.fullmatch(date_fact.normalized_value)
            ):
                date_text = f" on {date_fact.normalized_value}"

            mapped = value_fact.fact_id in mapped_fact_ids
            if mapped:
                ending = "; mapped to a doctor-verified observation."
            else:
                ending = (
                    " (doctor-verified document value; not mapped to an observation "
                    "and not compared)."
                )
                uncertainties.append(
                    f"Selected document {test_label} value stays document-only under the "
                    "closed observation mapping."
                )
            keys: list[str] = []
            for fact in (value_fact, name_fact, date_fact, unit_fact):
                if fact is not None:
                    keys.extend(catalog.fact_keys.get(fact.fact_id, [])[:1])
            raw_claims.append(
                {
                    "text": f"Selected document {test_label}: {value_with_unit}{date_text}{ending}",
                    "evidence_keys": list(dict.fromkeys(keys))[:6],
                }
            )

        compared_currents = {comp.current_observation_id for comp in request.comparisons}
        if not raw_claims:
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
                    raw_claims.append(
                        {
                            "text": (
                                f"{label}: {normalize_number(str(row.value))} {row.unit.value} "
                                f"recorded on {row.measured_at[:10]}{_trust_suffix(basis)}."
                            ),
                            "evidence_keys": [catalog.observation_keys[row.observation_id]],
                        }
                    )
            for fact in request.verified_facts:
                if len(raw_claims) >= 1:
                    break
                if fact.field_name is FactField.VALUE:
                    continue
                value_text = " ".join((fact.normalized_value or "").split())[:80]
                if not value_text or content_violations(value_text):
                    continue
                raw_claims.append(
                    {
                        "text": (
                            f"Selected document {FIELD_LABELS[fact.field_name.value]}: "
                            f"{value_text} (doctor-verified document fact)."
                        ),
                        "evidence_keys": catalog.fact_keys.get(fact.fact_id, [])[:1],
                    }
                )

        validated = validate_model_claims(raw_claims, request=request, catalog=catalog)
        if validated.dropped_count or not validated.accepted:
            # Never silently drop a broken template sentence to "make it work".
            raise ValueError(
                "deterministic fallback could not represent supplied evidence without "
                f"violations: {[code.value for code in validated.violation_codes]}"
            )

        if request.exclusions_count:
            uncertainties.append(
                f"{request.exclusions_count} historical observation row(s) excluded by "
                "deterministic source/admissibility checks."
            )
        for item in uncertainties:
            if content_violations(item) or len(item) > 240:
                raise ValueError("deterministic uncertainty violated content bounds")

        resolved_banner = banner or (
            FALLBACK_BANNER
            if execution_status == "fallback_no_model"
            else f"{FALLBACK_BANNER} ({execution_status})."
        )
        validation_outcome = (
            ValidationOutcome.ACCEPT
            if execution_status == "fallback_no_model" and not prior_violations
            else ValidationOutcome.FALLBACK_SELECTED
        )
        summary = DraftSummary(
            draft_id=draft_id,
            provider=DraftProvider.DETERMINISTIC_FALLBACK,
            model=None,
            execution_status=DraftExecutionStatus(execution_status),
            prompt_version=request.prompt_version,
            latency_ms=latency_ms,
            claims=validated.accepted[: request.max_claims],
            uncertainties=uncertainties[:10],
            not_asserted=[NOT_ASSERTED_DEFAULT],
            disclaimer=DEMO_NOTICE,
            created_at=created_at,
        )
        metadata = {
            "provider": "deterministic_fallback",
            "execution_status": execution_status,
            "drafting_strategy": "deterministic_template",
            "prompt_version": request.prompt_version,
            "claims_count": str(len(summary.claims)),
        }
        if latency_ms is not None:
            metadata["latency_ms"] = str(latency_ms)
        return DraftOutcome(
            summary=summary,
            validation=ValidationDetail(
                validation_outcome=validation_outcome,
                attempt_index=attempt_index,
                violation_codes=list(prior_violations)[:6],
            ),
            banner=resolved_banner,
            dropped_claim_count=0,
            model_metadata=metadata,
        )


__all__ = ["DeterministicFallbackProvider"]
