"""Pydantic schemas for Phase 7: Evidence-Based Real Operational Analytics."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

AnalyticsEventCategory = Literal[
    "conversation_turn",
    "knowledge_query",
    "nlu_inference",
    "voice_operation",
    "protected_action_lifecycle",
]
AnalyticsLanguageCode = Literal["en-IN", "hi-IN", "kn-IN"]
AnalyticsProviderId = Literal[
    "internal",
    "openai",
    "gemini",
    "deterministic_fallback",
    "smallest_pulse",
    "smallest_lightning",
    "browser_fallback",
]
AnalyticsOutcome = Literal[
    "answered",
    "clarification_needed",
    "unknown_escalated",
    "clinical_safety_blocked",
    "success",
    "fallback",
    "timeout",
    "error",
    "rejected",
    "completed",
]


class OperationalEventInput(BaseModel):
    """Strictly allowlisted, privacy-preserving operational analytics event."""

    dedup_key: Optional[str] = Field(default=None, min_length=4, max_length=120)
    event_category: AnalyticsEventCategory
    clinic_id: Optional[UUID] = None
    session_ref: str = Field(..., min_length=4, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    operation_id: Optional[UUID] = None
    department: Optional[str] = Field(default=None, min_length=2, max_length=48, pattern=r"^[A-Za-z0-9 _&-]+$")
    language_code: AnalyticsLanguageCode = "en-IN"
    provider_id: AnalyticsProviderId = "internal"
    outcome: AnalyticsOutcome
    duration_ms: Optional[int] = Field(default=None, ge=0, le=600000)
    is_demo_scenario: bool = False


class OperationalMetricDefinition(BaseModel):
    """Explicit numerator, denominator, time boundary & inclusion criteria for a metric."""

    metric_key: str
    label: str
    numerator: str
    denominator: str
    time_boundary: str
    inclusion_criteria: str
    sample_count: int = 0


class DailyOperationalTrendPoint(BaseModel):
    """Asia/Kolkata daily trend point derived from verified_actions & appointments."""

    date_ist: str
    total_unique_operations: int = 0
    verified_operations: int = 0
    failed_or_rejected_operations: int = 0
    recovered_operations: int = 0


class ProviderPerformanceItem(BaseModel):
    """Measured provider usage, fallback/error count & latency summary."""

    provider_id: str
    total_events: int = 0
    success_events: int = 0
    fallback_or_error_events: int = 0
    avg_latency_ms: Optional[float] = None
    p95_latency_ms: Optional[float] = None
    latency_sample_count: int = 0


class AutomationEffectivenessSummary(BaseModel):
    """Evidence-backed classification of recorded conversations (zero unverified automation claims)."""

    total_classified_conversations: int = 0
    verified_autonomous_completion: int = 0
    staff_assisted_completion: int = 0
    human_handoff: int = 0
    unresolved_request: int = 0
    abandoned_or_expired: int = 0
    unclassified: int = 0
    verified_autonomous_rate: Optional[float] = None
    methodology_note: str


class OperationalAnalyticsResponse(BaseModel):
    """Comprehensive evidence-based operational analytics response (Phase 7)."""

    scope_mode: str
    effective_clinic_id: Optional[UUID] = None
    date_from_ist: str
    date_to_ist: str
    timezone_display: str = "Asia/Kolkata"
    synthetic_data_notice: str
    contains_demo_scenarios: bool = False
    refreshed_at_ist: str

    # 1-6. Core Conversation & Unique Protected Operation Metrics
    total_recorded_conversations: int = 0
    total_protected_action_requests: int = 0
    verified_successful_operations: int = 0
    failed_and_rejected_operations: int = 0
    pending_and_uncertain_operations: int = 0
    recovered_operations: int = 0
    verified_operation_success_rate: Optional[float] = None
    recovery_success_rate: Optional[float] = None

    # 7-8. Booking, Rescheduling & Cancellation Metrics
    booking_requests: int = 0
    verified_bookings: int = 0
    verified_booking_conversion_rate: Optional[float] = None
    verified_reschedules: int = 0
    verified_cancellations: int = 0
    appointment_outcome_distribution: Dict[str, int] = Field(default_factory=dict)

    # 9-11. Handoff Volume, Staff Latency & Urgent SLA Breaches
    handoff_request_volume: int = 0
    handoff_status_distribution: Dict[str, int] = Field(default_factory=dict)
    avg_handoff_ack_seconds: Optional[float] = None
    handoff_ack_sample_count: int = 0
    avg_handoff_resolution_seconds: Optional[float] = None
    handoff_resolution_sample_count: int = 0
    urgent_handoff_sla_breaches: int = 0

    # 12-13. Callback Volume, Completion Rate & Expired Windows
    callback_request_volume: int = 0
    callback_completed_count: int = 0
    callback_completion_rate: Optional[float] = None
    expired_callback_windows: int = 0
    callback_status_distribution: Dict[str, int] = Field(default_factory=dict)

    # 14. Laboratory Report Status Distribution
    lab_report_total: int = 0
    lab_report_status_distribution: Dict[str, int] = Field(default_factory=dict)

    # 15. Hospital Knowledge Answer & Escalation Volume
    knowledge_query_volume: int = 0
    knowledge_answered_count: int = 0
    knowledge_clarification_count: int = 0
    knowledge_escalated_count: int = 0
    knowledge_safety_blocked_count: int = 0
    knowledge_answer_rate: Optional[float] = None

    # 16-18. Language Usage, Provider Performance & Measured Response Latency
    language_usage_distribution: Dict[str, int] = Field(default_factory=dict)
    provider_performance: List[ProviderPerformanceItem] = Field(default_factory=list)
    nlu_fallback_count: int = 0
    nlu_fallback_rate: Optional[float] = None
    overall_avg_response_latency_ms: Optional[float] = None
    overall_p95_response_latency_ms: Optional[float] = None
    latency_sample_count: int = 0

    # Automation Effectiveness (6-way server-verified breakdown)
    automation_effectiveness: AutomationEffectivenessSummary

    # Daily Trend (Asia/Kolkata)
    daily_operation_trends: List[DailyOperationalTrendPoint] = Field(default_factory=list)

    # Transparency: Metric Definitions & Unsupported Metrics
    metric_definitions: List[OperationalMetricDefinition] = Field(default_factory=list)
    unsupported_metrics: List[str] = Field(default_factory=list)
