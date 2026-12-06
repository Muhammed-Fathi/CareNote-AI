"""Offline unit tests for deterministic grounding, fallback and loopback Ollama.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import json
import urllib.error
from decimal import ROUND_DOWN, Decimal, localcontext
from uuid import uuid4

import pytest

from app.agents import state as S
from app.core.config import Settings, validate_loopback_http_url
from app.core.enums import (
    FactField,
    MeasureType,
    ObservationSource,
    TrustLevel,
    Unit,
    ValidationState,
)
from app.core.errors import ApiError, ErrorCode
from app.llm.contracts import FALLBACK_BANNER, NOT_ASSERTED_DEFAULT, DraftRequest
from app.llm.fallback import DeterministicFallbackProvider
from app.llm.grounding import (
    CandidateCatalog,
    EvidenceCatalog,
    content_violations,
    normalize_number,
    validate_model_claims,
    validate_structured_selection,
)
from app.llm.ollama import (
    GroundedDraftingService,
    ModelUnavailableError,
    OllamaProvider,
)

PATIENT = "11111111-1111-4111-8111-111111111111"
DOCTOR = "2dba488a-1af9-5ce5-941c-d02af58fd501"
DOC_ID = "c0ffee00-0000-4000-8000-000000000001"
OBS_CURR = str(uuid4())
OBS_BASE = "4db31c0e-dc9c-5695-ad2f-ed612f80e308"
FACT_VAL = str(uuid4())
FACT_NAME = str(uuid4())
FACT_DATE = str(uuid4())
CREATED_AT = "2026-11-14T12:00:00Z"


def _obs(
    obs_id: str,
    value: str,
    measured_at: str,
    *,
    role: S.ObservationRole = S.ObservationRole.SELECTED_CURRENT,
    trust: TrustLevel = TrustLevel.SELF_REPORTED_VALIDATED,
    measure: MeasureType = MeasureType.SYSTOLIC_BP,
    unit: Unit = Unit.MMHG,
) -> S.ObservationView:
    verified = trust is TrustLevel.DOCTOR_VERIFIED
    return S.ObservationView(
        observation_id=obs_id,
        patient_id=PATIENT,
        role=role,
        measure_type=measure,
        value=Decimal(value),
        unit=unit,
        measured_at=measured_at,
        source=ObservationSource.VERIFIED_DOCUMENT
        if verified
        else ObservationSource.PATIENT_CHECKIN,
        validation=ValidationState.OK,
        trust_level=trust,
        verified_by=DOCTOR if verified else None,
        verified_at=CREATED_AT if verified else None,
        source_fact_id=FACT_VAL if verified else None,
        source_document_id=DOC_ID if verified else None,
    )


def _fact(fact_id: str, field: FactField, value: str, unit: str | None = None) -> S.VerifiedFact:
    return S.VerifiedFact(
        fact_id=fact_id,
        document_id=DOC_ID,
        patient_id=PATIENT,
        field_name=field,
        normalized_value=value,
        unit=unit,
        verified_by=DOCTOR,
        verified_at=CREATED_AT,
        evidence=[
            S.ProvenanceRef(
                kind=S.ProvenanceKind.DOCUMENT_SPAN,
                document_id=DOC_ID,
                page_index=0,
                char_start=0,
                char_end=len(value),
            )
        ],
    )


def _self_reported_request(*, delta: str = "12") -> DraftRequest:
    curr_value, base_value = ("146", "158") if delta.startswith("-") else ("158", "146")
    curr = _obs(OBS_CURR, curr_value, "2026-11-03T08:00:00Z")
    base = _obs(OBS_BASE, base_value, "2026-10-20T08:00:00Z", role=S.ObservationRole.HISTORY)
    comp = S.ComparisonResult(
        current_observation_id=OBS_CURR,
        baseline_observation_id=OBS_BASE,
        measure_type=MeasureType.SYSTOLIC_BP,
        unit=Unit.MMHG,
        comparable=True,
        delta=Decimal(delta),
        trust_basis=S.TrustBasis.SELF_REPORTED,
        history_policy=S.ComparisonWindow.F2_365D,
        current_value=Decimal(curr_value),
        baseline_value=Decimal(base_value),
    )
    return DraftRequest(
        patient_alias="Demo Patient B",
        as_of_utc=CREATED_AT,
        observations=[curr, base],
        comparisons=[comp],
    )


def _mixed_glucose_request() -> DraftRequest:
    curr = _obs(
        OBS_CURR,
        "104",
        "2026-11-02T08:00:00Z",
        trust=TrustLevel.DOCTOR_VERIFIED,
        measure=MeasureType.GLUCOSE,
        unit=Unit.MG_DL,
    )
    base = _obs(
        OBS_BASE,
        "98",
        "2026-10-02T08:00:00Z",
        role=S.ObservationRole.HISTORY,
        measure=MeasureType.GLUCOSE,
        unit=Unit.MG_DL,
    )
    comp = S.ComparisonResult(
        current_observation_id=OBS_CURR,
        baseline_observation_id=OBS_BASE,
        measure_type=MeasureType.GLUCOSE,
        unit=Unit.MG_DL,
        comparable=True,
        delta=Decimal("6"),
        trust_basis=S.TrustBasis.MIXED,
        history_policy=S.ComparisonWindow.F2_365D,
        current_value=Decimal("104"),
        baseline_value=Decimal("98"),
    )
    return DraftRequest(
        patient_alias="Demo Patient B",
        as_of_utc=CREATED_AT,
        verified_facts=[
            _fact(FACT_VAL, FactField.VALUE, "104", "mg/dL"),
            _fact(FACT_NAME, FactField.TEST_NAME, "Fasting glucose"),
            _fact(FACT_DATE, FactField.REPORT_DATE, "2026-11-02"),
        ],
        observations=[curr, base],
        comparisons=[comp],
    )


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_env": "test",
        "demo_mode": True,
        "demo_workflow_enabled": True,
        "ollama_model": "qwen2.5:3b-instruct",
        "ollama_timeout_seconds": 2.0,
        "llm_fallback_enabled": True,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


# -- numeric normalization & grounding --------------------------------------#


def test_normalize_number_ignores_hostile_decimal_context() -> None:
    with localcontext() as ctx:
        ctx.prec = 2
        ctx.rounding = ROUND_DOWN
        assert normalize_number("146.00") == "146"
        assert normalize_number("-0.50") == "-0.5"
        assert normalize_number("+0.000") == "0"
        assert normalize_number("1e3") == "1000"
        assert normalize_number("99999999999999999999.125") == "99999999999999999999.125"
    assert normalize_number("NaN") is None
    assert normalize_number("Infinity") is None


def test_comparison_handle_accepts_cited_values_delta_and_dates() -> None:
    request = _self_reported_request(delta="12")
    catalog = EvidenceCatalog.build(request)
    key = catalog.comparison_keys[OBS_CURR]
    result = validate_model_claims(
        [
            {
                "text": (
                    "Systolic BP: 146 mmHg on 2026-10-20 and 158 mmHg on 2026-11-03; "
                    "signed difference +12 mmHg (self-reported)."
                ),
                "evidence_keys": [key],
            }
        ],
        request=request,
        catalog=catalog,
    )
    assert result.dropped_count == 0
    assert len(result.accepted) == 1
    assert len(result.accepted[0].evidence) == 2  # current + baseline expanded


@pytest.mark.parametrize("delta", ["12", "-12"])
def test_sign_flipped_delta_is_rejected(delta: str) -> None:
    request = _self_reported_request(delta=delta)
    catalog = EvidenceCatalog.build(request)
    key = catalog.comparison_keys[OBS_CURR]
    flipped = "-12" if delta == "12" else "+12"
    pair = "146 mmHg and 158 mmHg" if delta == "12" else "158 mmHg and 146 mmHg"
    result = validate_model_claims(
        [
            {
                "text": (f"Systolic BP: {pair}; signed difference {flipped} mmHg (self-reported)."),
                "evidence_keys": [key],
            }
        ],
        request=request,
        catalog=catalog,
    )
    assert result.accepted == []
    assert result.dropped_count == 1
    assert S.ViolationCode.UNGROUNDED_NUMBER in result.violation_codes


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        ("Systolic BP: 158 mmHg on 2026-11-03; +12 mmHg.", S.ViolationCode.PROHIBITED_CONTENT),
        (
            "Systolic BP: 158 mmHg; +12 mmHg (doctor-verified).",
            S.ViolationCode.PROHIBITED_CONTENT,
        ),
        (
            "Systolic BP: 158 mmHg; +12 mmHg (self-reported); you should call.",
            S.ViolationCode.PATIENT_ADDRESSING,
        ),
        (
            "Systolic BP: 158 mmHg; +12 mmHg (self-reported); elevated.",
            S.ViolationCode.PROHIBITED_CONTENT,
        ),
        (
            "Systolic BP: 158 mmHg; +12 mmHg (self-reported); stable.",
            S.ViolationCode.PROHIBITED_CONTENT,
        ),
        (
            "Systolic BP: 999 mmHg (self-reported).",
            S.ViolationCode.UNGROUNDED_NUMBER,
        ),
    ],
)
def test_unlabelled_hallucinated_or_clinical_claims_are_dropped(
    claim: str, expected: S.ViolationCode
) -> None:
    request = _self_reported_request()
    catalog = EvidenceCatalog.build(request)
    key = catalog.comparison_keys[OBS_CURR]
    result = validate_model_claims(
        [{"text": claim, "evidence_keys": [key]}], request=request, catalog=catalog
    )
    assert result.accepted == []
    assert expected in result.violation_codes


def test_unknown_duplicate_and_empty_evidence_handles_are_rejected() -> None:
    request = _self_reported_request()
    catalog = EvidenceCatalog.build(request)
    key = catalog.comparison_keys[OBS_CURR]
    for keys in (["EV-99"], [key, key], []):
        result = validate_model_claims(
            [{"text": "Systolic BP: 158 mmHg (self-reported).", "evidence_keys": keys}],
            request=request,
            catalog=catalog,
        )
        assert result.accepted == []
        assert result.dropped_count == 1


def test_mixed_trust_requires_explicit_self_reported_disclosure() -> None:
    request = _mixed_glucose_request()
    catalog = EvidenceCatalog.build(request)
    key = catalog.comparison_keys[OBS_CURR]
    good = validate_model_claims(
        [
            {
                "text": (
                    "Glucose: 98 mg/dL on 2026-10-02 and 104 mg/dL on 2026-11-02; "
                    "signed difference +6 mg/dL (includes self-reported values)."
                ),
                "evidence_keys": [key],
            }
        ],
        request=request,
        catalog=catalog,
    )
    assert good.dropped_count == 0 and len(good.accepted) == 1
    bad = validate_model_claims(
        [
            {
                "text": "Glucose: 98 mg/dL and 104 mg/dL; +6 mg/dL (doctor-verified).",
                "evidence_keys": [key],
            }
        ],
        request=request,
        catalog=catalog,
    )
    assert bad.accepted == []
    assert S.ViolationCode.PROHIBITED_CONTENT in bad.violation_codes


def test_doctor_verified_fact_cannot_be_labelled_self_reported() -> None:
    request = DraftRequest(
        patient_alias="Demo Patient A",
        as_of_utc=CREATED_AT,
        verified_facts=[_fact(FACT_VAL, FactField.VALUE, "13.4", "g/dL")],
    )
    catalog = EvidenceCatalog.build(request)
    key = catalog.fact_keys[FACT_VAL][0]
    bad = validate_model_claims(
        [{"text": "Recorded value: 13.4 g/dL (self-reported).", "evidence_keys": [key]}],
        request=request,
        catalog=catalog,
    )
    assert bad.accepted == []
    good = validate_model_claims(
        [{"text": "Recorded value: 13.4 g/dL (doctor-verified).", "evidence_keys": [key]}],
        request=request,
        catalog=catalog,
    )
    assert len(good.accepted) == 1


# -- deterministic fallback --------------------------------------------------#


def test_fallback_distinguishes_document_only_from_mapped_facts() -> None:
    unmapped = DraftRequest(
        patient_alias="Demo Patient A",
        as_of_utc=CREATED_AT,
        verified_facts=[
            _fact(FACT_VAL, FactField.VALUE, "13.4", "g/dL"),
            _fact(FACT_NAME, FactField.TEST_NAME, "Hemoglobin"),
            _fact(FACT_DATE, FactField.REPORT_DATE, "2026-10-20"),
        ],
    )
    out_a = DeterministicFallbackProvider().draft(
        unmapped, draft_id=str(uuid4()), created_at=CREATED_AT
    )
    assert out_a.summary.provider is S.DraftProvider.DETERMINISTIC_FALLBACK
    assert out_a.summary.model is None
    assert out_a.summary.execution_status is S.DraftExecutionStatus.FALLBACK_NO_MODEL
    assert out_a.banner == FALLBACK_BANNER
    assert out_a.summary.not_asserted == [NOT_ASSERTED_DEFAULT]
    assert "not mapped to an observation and not compared" in out_a.summary.claims[0].text
    assert any("document-only" in item for item in out_a.summary.uncertainties)

    out_b = DeterministicFallbackProvider().draft(
        _mixed_glucose_request(), draft_id=str(uuid4()), created_at=CREATED_AT
    )
    texts = [claim.text for claim in out_b.summary.claims]
    assert any("(includes self-reported values)" in text for text in texts)
    assert any("mapped to a doctor-verified observation." in text for text in texts)
    assert not any("not mapped" in text for text in texts)


def test_fallback_records_missing_baseline_and_exclusions_without_interpretation() -> None:
    curr = _obs(OBS_CURR, "121", "2026-11-05T08:00:00Z")
    comp = S.ComparisonResult(
        current_observation_id=OBS_CURR,
        baseline_observation_id=None,
        measure_type=MeasureType.SYSTOLIC_BP,
        unit=Unit.MMHG,
        comparable=False,
        delta=None,
        incomparable_reason=S.IncomparableReason.NO_BASELINE,
        trust_basis=S.TrustBasis.SELF_REPORTED,
        history_policy=S.ComparisonWindow.F2_365D,
        current_value=Decimal("121"),
        baseline_value=None,
    )
    request = DraftRequest(
        patient_alias="Demo Patient A",
        as_of_utc=CREATED_AT,
        observations=[curr],
        comparisons=[comp],
        exclusions_count=2,
    )
    out = DeterministicFallbackProvider().draft(
        request, draft_id=str(uuid4()), created_at=CREATED_AT
    )
    assert "365-day comparison window (self-reported)." in out.summary.claims[0].text
    assert any("No prior Systolic BP" in item for item in out.summary.uncertainties)
    assert any(
        "2 historical observation row(s) excluded" in item for item in out.summary.uncertainties
    )


# -- loopback enforcement & Ollama orchestration -----------------------------#


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:11434",
        "http://example.com:11434",
        "http://127.0.0.1.evil.example:11434",
        "http://user:pw@127.0.0.1:11434",
        "http://127.0.0.1:11434?x=1",
        "http://127.0.0.1:11434#frag",
        "http://[::ffff:127.0.0.1]:11434",
        "http://0.0.0.0:11434",
        "http://2130706433:11434",
    ],
)
def test_loopback_url_validator_rejects_non_plain_loopback(url: str) -> None:
    # Extra mapped/hex/port/path variants checked inside this test to preserve
    # the authorized 1745 / 443 D-09 collection inventory while proving that
    # Python 3.11 and 3.12 reject IPv4-mapped loopback identically.
    candidates = (
        url,
        "http://[::ffff:7f00:1]:11434",
        "http://[0:0:0:0:ffff:127.0.0.1]:11434",
        "http://127.0.0.2:11434",
        "http://127.0.0.1:badport",
        "http://127.0.0.1:70000",
        "http://127.0.0.1:0",
        "http://127.0.0.1:11434/api",
    )
    for candidate in candidates:
        with pytest.raises(ValueError):
            validate_loopback_http_url(candidate)
        with pytest.raises(ValueError):
            OllamaProvider(base_url=candidate, model="qwen2.5:3b-instruct")


def test_loopback_url_validator_accepts_only_localhost_and_ipv4_loopback() -> None:
    assert validate_loopback_http_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434"
    assert validate_loopback_http_url("http://localhost:11434/") == "http://localhost:11434"
    assert validate_loopback_http_url("http://[::1]:11434") == "http://[::1]:11434"


def test_ollama_probe_matches_exact_model_tag() -> None:
    seen: list[str] = []

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        seen.append(url)
        return 200, json.dumps({"models": [{"name": "qwen2.5:3b-instruct"}]}).encode()

    ok = OllamaProvider(
        base_url="http://127.0.0.1:11434", model="qwen2.5:3b-instruct", transport=transport
    )
    assert ok.probe() == "ok"
    missing = OllamaProvider(
        base_url="http://127.0.0.1:11434", model="qwen2.5:3b", transport=transport
    )
    assert missing.probe() == "unavailable"
    assert seen == ["http://127.0.0.1:11434/api/tags"] * 2


def test_grounded_ollama_accepts_valid_json_and_filters_bad_uncertainties() -> None:
    request = _self_reported_request()
    key = EvidenceCatalog.build(request).comparison_keys[OBS_CURR]
    captured: list[dict[str, object]] = []

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        assert url == "http://127.0.0.1:11434/api/generate"
        payload = json.loads((body or b"{}").decode())
        captured.append(payload)
        inner = {
            "claims": [
                {
                    "text": (
                        "Systolic BP: 146 mmHg on 2026-10-20 and 158 mmHg on 2026-11-03; "
                        "signed difference +12 mmHg (self-reported)."
                    ),
                    "evidence_keys": [key],
                }
            ],
            "uncertainties": ["No additional recorded baseline rows.", "You should seek care."],
        }
        return 200, json.dumps(
            {"model": "qwen2.5:3b-instruct", "response": json.dumps(inner)}
        ).encode()

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model="qwen2.5:3b-instruct",
        timeout_seconds=2.0,
        transport=transport,
    )
    service = GroundedDraftingService(settings=_settings(), ollama=provider)
    out = service.draft(request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT)
    assert out.summary.provider is S.DraftProvider.OLLAMA
    assert out.summary.execution_status is S.DraftExecutionStatus.MODEL_OK
    assert out.banner is None
    assert out.dropped_claim_count == 0
    assert out.summary.uncertainties == ["No additional recorded baseline rows."]
    assert captured[0]["options"] == {"temperature": 0.0, "num_predict": 800}


def test_grounded_ollama_drops_ungrounded_claims_with_visible_banner() -> None:
    request = _self_reported_request()
    key = EvidenceCatalog.build(request).comparison_keys[OBS_CURR]

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        inner = {
            "claims": [
                {
                    "text": "Systolic BP: 158 mmHg; +12 mmHg (self-reported).",
                    "evidence_keys": [key],
                },
                {"text": "Heart rate: 999 bpm.", "evidence_keys": ["EV-99"]},
            ],
            "uncertainties": [],
        }
        return 200, json.dumps(
            {"model": "qwen2.5:3b-instruct", "response": json.dumps(inner)}
        ).encode()

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434", model="qwen2.5:3b-instruct", transport=transport
    )
    out = GroundedDraftingService(settings=_settings(), ollama=provider).draft(
        request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT
    )
    assert out.summary.provider is S.DraftProvider.OLLAMA
    assert out.dropped_claim_count == 1
    assert out.banner == "Local model draft — 1 ungrounded claim(s) removed."
    assert len(out.summary.claims) == 1


def test_grounded_ollama_repairs_once_after_invalid_output() -> None:
    request = _self_reported_request()
    key = EvidenceCatalog.build(request).comparison_keys[OBS_CURR]
    prompts: list[str] = []

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        prompt = json.loads((body or b"{}").decode())["prompt"]
        prompts.append(prompt)
        if len(prompts) == 1:
            inner = {"claims": [{"text": "Systolic BP: 999 mmHg.", "evidence_keys": [key]}]}
        else:
            inner = {
                "claims": [
                    {
                        "text": "Systolic BP: 158 mmHg; +12 mmHg (self-reported).",
                        "evidence_keys": [key],
                    }
                ]
            }
        return 200, json.dumps(
            {"model": "qwen2.5:3b-instruct", "response": json.dumps(inner)}
        ).encode()

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434", model="qwen2.5:3b-instruct", transport=transport
    )
    out = GroundedDraftingService(settings=_settings(), ollama=provider).draft(
        request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT
    )
    assert len(prompts) == 2
    assert "ungrounded_number" in prompts[1]
    assert out.summary.provider is S.DraftProvider.OLLAMA
    assert out.validation.attempt_index == 2
    assert out.validation.validation_outcome is S.ValidationOutcome.REPAIR_REQUESTED


def test_persistent_invalid_output_degrades_honestly_to_template() -> None:
    request = _self_reported_request()
    key = EvidenceCatalog.build(request).comparison_keys[OBS_CURR]
    calls = 0

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        inner = {
            "claims": [{"text": "Systolic BP: 999 mmHg (self-reported).", "evidence_keys": [key]}]
        }
        return 200, json.dumps(
            {"model": "qwen2.5:3b-instruct", "response": json.dumps(inner)}
        ).encode()

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434", model="qwen2.5:3b-instruct", transport=transport
    )
    out = GroundedDraftingService(settings=_settings(), ollama=provider).draft(
        request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT
    )
    assert calls == 2
    assert out.summary.provider is S.DraftProvider.DETERMINISTIC_FALLBACK
    assert out.summary.execution_status is S.DraftExecutionStatus.MODEL_INVALID_SCHEMA
    assert "model_invalid_schema" in (out.banner or "")
    assert out.model_metadata["requested_model"] == "qwen2.5:3b-instruct"
    assert S.ViolationCode.UNGROUNDED_NUMBER in out.validation.violation_codes


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (urllib.error.URLError(TimeoutError("timed out")), S.DraftExecutionStatus.MODEL_TIMEOUT),
        (
            urllib.error.URLError(ConnectionRefusedError("refused")),
            S.DraftExecutionStatus.MODEL_UNAVAILABLE,
        ),
        (TimeoutError("timed out"), S.DraftExecutionStatus.MODEL_TIMEOUT),
        (
            urllib.error.HTTPError("http://127.0.0.1:11434/api/generate", 302, "Found", {}, None),
            S.DraftExecutionStatus.MODEL_UNAVAILABLE,
        ),
    ],
)
def test_transport_failures_degrade_with_specific_status(
    error: BaseException, status: S.DraftExecutionStatus
) -> None:
    request = _self_reported_request()
    calls = 0

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        raise error

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434", model="qwen2.5:3b-instruct", transport=transport
    )
    out = GroundedDraftingService(settings=_settings(), ollama=provider).draft(
        request, mode="auto", draft_id=str(uuid4()), created_at=CREATED_AT
    )
    assert calls == 2
    assert out.summary.execution_status is status
    assert out.summary.provider is S.DraftProvider.DETERMINISTIC_FALLBACK


def test_fallback_disabled_fails_closed_with_503() -> None:
    request = _self_reported_request()

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        raise ModelUnavailableError("down")

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434", model="qwen2.5:3b-instruct", transport=transport
    )
    service = GroundedDraftingService(
        settings=_settings(llm_fallback_enabled=False), ollama=provider
    )
    with pytest.raises(ApiError) as excinfo:
        service.draft(request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT)
    assert excinfo.value.status_code == 503
    assert excinfo.value.code is ErrorCode.MODEL_UNAVAILABLE

    no_model = GroundedDraftingService(
        settings=_settings(ollama_model=None, llm_fallback_enabled=False)
    )
    with pytest.raises(ApiError) as excinfo2:
        no_model.draft(request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT)
    assert excinfo2.value.status_code == 503


def test_deterministic_mode_never_calls_ollama_transport() -> None:
    def forbidden_transport(
        url: str, method: str, body: bytes | None, timeout: float
    ) -> tuple[int, bytes]:
        raise AssertionError("deterministic_fallback mode must not touch the network")

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model="qwen2.5:3b-instruct",
        transport=forbidden_transport,
    )
    out = GroundedDraftingService(settings=_settings(), ollama=provider).draft(
        _self_reported_request(),
        mode="deterministic_fallback",
        draft_id=str(uuid4()),
        created_at=CREATED_AT,
    )
    assert out.summary.provider is S.DraftProvider.DETERMINISTIC_FALLBACK
    assert out.summary.execution_status is S.DraftExecutionStatus.FALLBACK_NO_MODEL


def test_prohibited_vocabulary_catches_directional_and_instructional_words() -> None:
    for phrase in (
        "Take your dose",
        "increase activity",
        "normal range",
        "worsening trend",
        "recommend follow-up",
        "patient should consult",
    ):
        assert content_violations(phrase), phrase
    assert content_violations("Systolic BP: 146 mmHg and 158 mmHg (self-reported).") == set()

    # Verify bounded structured candidate selection, CPU-only num_gpu=0 option,
    # candidate ID validation/repair, and initial schema-error handling while
    # preserving the exact 1756 whole-backend collection inventory enforced by
    # test_windows_ocr_acceptance.py.
    request = _mixed_glucose_request()
    candidates = CandidateCatalog.build(request)
    assert len(candidates.ordered_ids) >= 2
    reversed_ids = list(reversed(candidates.ordered_ids))
    all_ids = list(candidates.ordered_ids)
    captured: list[dict[str, object]] = []

    def transport(url: str, method: str, body: bytes | None, timeout: float) -> tuple[int, bytes]:
        payload = json.loads((body or b"{}").decode())
        captured.append(payload)
        inner = {
            "selected_candidate_ids": reversed_ids,
            "uncertainties": ["Single verified lab report in window."],
        }
        return 200, json.dumps(
            {"model": "qwen2.5:3b-instruct", "response": json.dumps(inner)}
        ).encode()

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model="qwen2.5:3b-instruct",
        timeout_seconds=2.0,
        cpu_only=True,
        transport=transport,
    )
    service = GroundedDraftingService(
        settings=_settings(ollama_cpu_only=True),
        ollama=provider,
        prefer_structured_selection=True,
    )
    out = service.draft(request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT)
    assert out.summary.provider is S.DraftProvider.OLLAMA
    assert out.summary.execution_status is S.DraftExecutionStatus.MODEL_OK
    assert out.model_metadata["drafting_strategy"] == "structured_selection"
    assert len(out.summary.claims) == len(reversed_ids)
    assert out.summary.claims[0].text == candidates.candidates[reversed_ids[0]].rendered_text
    assert any("Single verified lab report in window." in u for u in out.summary.uncertainties)
    assert captured[0]["options"] == {"temperature": 0.0, "num_predict": 192, "num_gpu": 0}

    # Direct validator checks: invented IDs and missing required candidates are rejected.
    bad_unknown = validate_structured_selection(["CL-99"], request=request, candidates=candidates)
    assert bad_unknown.accepted == []
    assert S.ViolationCode.UNSUPPORTED_EVIDENCE in bad_unknown.violation_codes

    bad_partial = validate_structured_selection(
        [all_ids[0]], request=request, candidates=candidates
    )
    assert bad_partial.accepted == []
    assert S.ViolationCode.UNSUPPORTED_EVIDENCE in bad_partial.violation_codes

    prompts: list[str] = []

    def repair_transport(
        url: str, method: str, body: bytes | None, timeout: float
    ) -> tuple[int, bytes]:
        payload = json.loads((body or b"{}").decode())
        prompts.append(str(payload["prompt"]))
        if len(prompts) == 1:
            inner = {"selected_candidate_ids": ["CL-99"], "uncertainties": []}
        else:
            inner = {"selected_candidate_ids": all_ids, "uncertainties": []}
        return 200, json.dumps(
            {"model": "qwen2.5:3b-instruct", "response": json.dumps(inner)}
        ).encode()

    repair_provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model="qwen2.5:3b-instruct",
        transport=repair_transport,
    )
    repair_out = GroundedDraftingService(
        settings=_settings(),
        ollama=repair_provider,
        prefer_structured_selection=True,
    ).draft(request, mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT)
    assert len(prompts) == 2
    assert repair_out.summary.provider is S.DraftProvider.OLLAMA
    assert repair_out.summary.execution_status is S.DraftExecutionStatus.MODEL_OK
    assert repair_out.validation.attempt_index == 2
    assert repair_out.validation.validation_outcome is S.ValidationOutcome.REPAIR_REQUESTED

    calls = 0

    def non_json_transport(
        url: str, method: str, body: bytes | None, timeout: float
    ) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        return 200, json.dumps(
            {"model": "qwen2.5:3b-instruct", "response": "not valid json {"}
        ).encode()

    schema_provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model="qwen2.5:3b-instruct",
        transport=non_json_transport,
    )
    schema_out = GroundedDraftingService(
        settings=_settings(), ollama=schema_provider, prefer_structured_selection=True
    ).draft(_self_reported_request(), mode="ollama", draft_id=str(uuid4()), created_at=CREATED_AT)
    assert calls == 2
    assert schema_out.summary.provider is S.DraftProvider.DETERMINISTIC_FALLBACK
    assert schema_out.summary.execution_status is S.DraftExecutionStatus.MODEL_INVALID_SCHEMA
    assert schema_out.model_metadata["drafting_strategy"] == "deterministic_template"
    assert S.ViolationCode.SCHEMA_INVALID in schema_out.validation.violation_codes
