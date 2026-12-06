"""Typed request/outcome boundary shared by Ollama and deterministic fallback.

Mirrors ``CTR-LLM-001`` §1 against the accepted S0 state models: inputs are only
F2-verified facts, admissible observations, and F2 comparisons. No ORM rows, raw
page bodies, client-supplied thresholds, or patient instructions exist here.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.agents.state import (
    DEMO_NOTICE,
    ComparisonResult,
    DraftSummary,
    ObservationView,
    ProvenanceRef,
    TrustBasis,
    ValidationDetail,
    VerifiedFact,
)

PROMPT_VERSION = "draft-v1"
FALLBACK_BANNER = "Template summary — local model not used"
NOT_ASSERTED_DEFAULT = (
    "No clinical interpretation, care instruction, or risk assessment is asserted."
)
DraftingStrategy = Literal["structured_selection", "free_text", "deterministic_template"]

MEASURE_LABELS: dict[str, str] = {
    "systolic_bp": "Systolic BP",
    "diastolic_bp": "Diastolic BP",
    "heart_rate": "Heart rate",
    "glucose": "Glucose",
}

FIELD_LABELS: dict[str, str] = {
    "report_date": "Report date",
    "test_name": "Test name",
    "value": "Recorded value",
    "unit": "Recorded unit",
    "reference_text": "Printed reference text",
}


class DraftClaimCandidate(BaseModel):
    """One deterministic, grounded candidate claim built from typed evidence.

    Used by bounded structured model-assisted drafting so a small local model
    (``qwen2.5:3b-instruct``) can select and order verified evidence items by
    compact candidate identifier (``CL-xx``) without re-typing numbers, dates,
    units, signed differences, or trust labels.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(pattern=r"^CL-[0-9]{2}$")
    kind: Literal[
        "comparison_comparable",
        "comparison_no_baseline",
        "document_value",
        "observation_current",
        "document_fact",
    ]
    summary_descriptor: str = Field(min_length=1, max_length=240)
    rendered_text: str = Field(min_length=1, max_length=400)
    evidence_keys: list[str] = Field(min_length=1, max_length=6)
    evidence: list[ProvenanceRef] = Field(min_length=1, max_length=6)
    trust_basis: TrustBasis
    required_for_coverage: bool = True
    uncertainty_note: str | None = Field(default=None, max_length=240)


class DraftRequest(BaseModel):
    """Evidence-only drafting input (``LLM_ADAPTER`` §1, reconciled to S0)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    patient_alias: str = Field(min_length=1, max_length=80)
    as_of_utc: str = Field(min_length=20, max_length=20)
    verified_facts: list[VerifiedFact] = Field(default_factory=list, max_length=20)
    observations: list[ObservationView] = Field(default_factory=list, max_length=20)
    comparisons: list[ComparisonResult] = Field(default_factory=list, max_length=20)
    exclusions_count: int = Field(default=0, ge=0, le=200)
    max_claims: int = Field(default=12, ge=1, le=20)
    tone: Literal["neutral_doctor_facing"] = "neutral_doctor_facing"
    prompt_version: str = Field(default=PROMPT_VERSION, pattern=r"^[a-z0-9][a-z0-9._-]{0,31}$")
    disclaimer: Literal["EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE"] = DEMO_NOTICE


class DraftOutcome(BaseModel):
    """A validated draft plus trace/audit facts (never free-text prompts)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: DraftSummary
    validation: ValidationDetail
    banner: str | None = Field(default=None, max_length=240)
    dropped_claim_count: int = Field(default=0, ge=0, le=100)
    model_metadata: dict[str, str] = Field(default_factory=dict, max_length=8)


class LLMProvider(Protocol):
    """Single-operation provider protocol (``LLM_ADAPTER`` §1)."""

    name: Literal["ollama", "deterministic_fallback"]

    def draft(self, request: DraftRequest) -> DraftOutcome: ...


__all__ = [
    "FALLBACK_BANNER",
    "FIELD_LABELS",
    "MEASURE_LABELS",
    "NOT_ASSERTED_DEFAULT",
    "PROMPT_VERSION",
    "DraftClaimCandidate",
    "DraftOutcome",
    "DraftRequest",
    "DraftingStrategy",
    "LLMProvider",
]
