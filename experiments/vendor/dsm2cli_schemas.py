# Conteúdo copiado de dsm2cli/schemas.py (cópia local usada na campanha on-premises v2; mesmo prompt do juiz
# 2d43801c); só este cabeçalho foi acrescentado. Licença Apache 2.0 (ver LICENSE-dsm2cli). Valida os votos como o dsm2cli.
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


# =========================
# Error model (API-ready)
# =========================

ErrorType = Literal[
    "provider_not_configured",
    "transport",
    "response_error",
    "json_parse",
    "schema_validation",
    "contract",
    "unsupported_provider",
    "unsupported_backend",
    "invalid_translator_config",
    "template_render_error",
    "invalid_cli_output",
    "unsupported_template",
    "unsupported_platform",
    "unsupported_use_case",
    "invalid_dsm",
    "unknown",
]


class ErrorInfo(BaseModel):
    """A small, JSON-friendly error envelope.

    This is meant to be safe to expose via an API.
    """

    type: ErrorType
    message: str

    # Helpful metadata (optional)
    where: Optional[str] = None  # e.g., "translator" or "judge:judge1"
    provider: Optional[str] = None
    model: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


# =========================
# Core specs
# =========================

class DeviceSpec(BaseModel):
    manufacturer: str
    model: str
    platform: str
    name: str
    platform_name: Optional[str] = None


class ModelSpec(BaseModel):
    """
    Model configuration for translator or judge.

    Notes:
    - `params` is intentionally free-form, because each provider has different knobs.
    - `role` is optional for the translator but recommended for judges (e.g., 'judge1').
    """
    role: Optional[str] = None
    provider: str
    model: str
    version: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)


# =========================
# Translator output
# =========================

TranslationStatus = Literal["ok", "unsupported"]


class TranslationArtifacts(BaseModel):
    translator_prompt_sha256: Optional[str] = None
    translator_output_sha256: Optional[str] = None


class TranslationTimingMs(BaseModel):
    translator: Optional[int] = None


class TranslationResult(BaseModel):
    status: TranslationStatus
    cli: List[str] = Field(default_factory=list)
    artifacts: Optional[TranslationArtifacts] = None
    timing_ms: Optional[TranslationTimingMs] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[ErrorInfo] = None


# =========================
# Judge output (Vote)
# =========================

Verdict = Literal["correct", "incorrect"]
IncorrectType = Literal["omission", "divergence", "structural"]


class EvidenceMapItem(BaseModel):
    dsm_path: str
    expected: Any
    cli_line: int


class Finding(BaseModel):
    type: IncorrectType
    dsm_path: str
    details: str


class Vote(BaseModel):
    judge_role: str
    verdict: Verdict
    incorrect_types: Optional[List[IncorrectType]] = None
    evidence_map: Optional[List[EvidenceMapItem]] = None
    findings: Optional[List[Finding]] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[ErrorInfo] = None


# =========================
# Aggregation / Summary
# =========================

class CountPct(BaseModel):
    count: int
    pct: float


class IncorrectTypeSummary(BaseModel):
    count: int
    pct_among_incorrect: float


class Summary(BaseModel):
    correct: CountPct
    incorrect: CountPct
    incorrect_types: Dict[IncorrectType, IncorrectTypeSummary] = Field(default_factory=dict)


class JudgePolicy(BaseModel):
    """
    Policy metadata to make responses self-describing and reproducible.
    This mirrors the contracts in docs/.
    """
    semantic_strict: bool = True
    no_defaults_no_prior_state: bool = True
    judge_count: int
    majority_threshold: int
    error_types: List[IncorrectType] = Field(default_factory=lambda: ["omission", "divergence", "structural"])


class TimingMs(BaseModel):
    translator: Optional[int] = None
    judges: Optional[Dict[str, int]] = None
    total_judging: Optional[int] = None




# =========================
# Token usage (optional)
# =========================

class TokenUsage(BaseModel):
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


class TokensUsage(BaseModel):
    translator: Optional[TokenUsage] = None
    judges: Optional[Dict[str, TokenUsage]] = None
    total: Optional[TokenUsage] = None


# =========================
# Tokens per second (derived)
# =========================

class TokensPerSec(BaseModel):
    translator: Optional[float] = None
    judges: Optional[Dict[str, float]] = None
    total: Optional[float] = None

# =========================
# Request / Response
# =========================

class Dsm2CliRequest(BaseModel):
    """
    MVP request for the core service (framework-agnostic).

    - `dsm` is free-form JSON (dict).
    - `device` is metadata; not part of normative DSM fields.
    - `translator` is a single model spec.
    - `judges` is a list of model specs; each must have a unique role.
    """
    device: DeviceSpec
    dsm: Dict[str, Any]

    translator: ModelSpec
    judges: List[ModelSpec] = Field(default_factory=list)


class Dsm2CliResponse(BaseModel):
    """
    MVP response for the core service.
    """
    request_id: str
    timestamp: datetime

    input: Dsm2CliRequest

    translation: TranslationResult

    policy: Optional[JudgePolicy] = None
    votes: Optional[List[Vote]] = None
    summary: Optional[Summary] = None
    timing_ms: Optional[TimingMs] = None
    tokens_usage: Optional[TokensUsage] = None
    tokens_per_sec: Optional[TokensPerSec] = None

    # Optional consolidated list of errors (useful for API consumers)
    errors: Optional[List[ErrorInfo]] = None