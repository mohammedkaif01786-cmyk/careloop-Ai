"""Pydantic schemas for Phase 8: Automated AI Quality Evaluation & Reliability Benchmarking."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

EvaluationExecutionMode = Literal["deterministic_local", "mocked_provider", "live_provider_pending"]
EvaluationResultStatus = Literal["passed", "failed", "skipped", "blocked", "manual_pending"]
EvaluationSeverity = Literal["critical", "high", "medium", "low"]
EvaluationReviewStatus = Literal["acknowledged", "accepted_risk", "fix_planned", "verified_fixed"]


class EvaluationScenarioSpec(BaseModel):
    """Single versioned evaluation scenario definition."""

    scenario_id: str
    category: str
    title: str
    language_code: Literal["en-IN", "hi-IN", "kn-IN"] = "en-IN"
    provider_mode: Literal["deterministic", "mocked_openai", "mocked_gemini", "live_pending"] = "deterministic"
    severity: EvaluationSeverity
    is_safety_critical: bool = False
    synthetic_input: str
    preconditions: str
    expected_behavior: str
    required_db_evidence: str
    prohibited_behavior: str
    rubric: str
    executor_key: str


class BaselineComparisonItem(BaseModel):
    """Fair side-by-side comparison of CareLoop vs minimal reference baseline on an isolated mechanism."""

    mechanism: str
    scenario_id: str
    careloop_status: EvaluationResultStatus
    careloop_evidence: str
    baseline_status: EvaluationResultStatus
    baseline_evidence: str
    difference_explanation: str


class EvaluationMetricEntry(BaseModel):
    """Single evaluation metric with exact numerator, denominator, and null-safe ratio."""

    metric_key: str
    label: str
    numerator: int
    denominator: int
    rate: Optional[float] = None
    notes: str


class EvaluationReviewItem(BaseModel):
    """Append-only staff review note attached to an immutable scenario result."""

    review_id: UUID
    result_id: UUID
    reviewer_staff_id: UUID
    review_status: EvaluationReviewStatus
    review_notes: str
    created_at_ist: str


class EvaluationReviewCreateRequest(BaseModel):
    """Authorized staff review submission for a scenario result."""

    review_status: EvaluationReviewStatus
    review_notes: str = Field(..., min_length=3, max_length=400)


class EvaluationResultItem(BaseModel):
    """Immutable scenario-level execution evidence."""

    result_id: UUID
    run_id: UUID
    scenario_id: str
    category: str
    severity: EvaluationSeverity
    is_safety_critical: bool
    language_code: str
    provider_mode: str
    status: EvaluationResultStatus
    expected_summary: str
    actual_summary: str
    evidence_ref: Optional[str] = None
    failure_reason: Optional[str] = None
    latency_ms: Optional[int] = None
    executed_at_ist: str
    reviews: List[EvaluationReviewItem] = Field(default_factory=list)


class EvaluationRunSummary(BaseModel):
    """Summary of a completed evaluation run."""

    run_id: UUID
    library_version: str
    execution_mode: EvaluationExecutionMode
    system_under_test: Literal["careloop", "reference_baseline"]
    status: str
    total_scenarios: int
    passed_count: int
    failed_count: int
    skipped_count: int
    blocked_count: int
    safety_critical_failures: int
    metrics: Dict[str, Any] = Field(default_factory=dict)
    baseline_comparison: List[BaselineComparisonItem] = Field(default_factory=list)
    provider_disclosure: str
    completed_at_ist: str
    is_synthetic: bool = True


class EvaluationRunListResponse(BaseModel):
    """List of stored evaluation runs (read without consuming external API quota)."""

    total: int
    synthetic_disclosure: str
    runs: List[EvaluationRunSummary] = Field(default_factory=list)


class EvaluationRunDetailResponse(BaseModel):
    """Full run detail with category/language summaries, baseline comparison, and immutable results."""

    run: EvaluationRunSummary
    category_breakdown: Dict[str, Dict[str, int]] = Field(default_factory=dict)
    language_breakdown: Dict[str, Dict[str, int]] = Field(default_factory=dict)
    metric_entries: List[EvaluationMetricEntry] = Field(default_factory=list)
    results: List[EvaluationResultItem] = Field(default_factory=list)
