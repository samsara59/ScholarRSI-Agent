"""Versioned contracts for the generic Evolution Runtime."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Protocol, runtime_checkable

EXECUTION_MODES = {"COMPOSITE", "GRANULAR"}
RUN_STATUSES = {
    "CREATED", "QUEUED", "RUNNING", "WAITING_DEPENDENCY", "BLOCKED",
    "FAILED", "RECOVERY_REQUIRED", "COMPLETED", "CANCELLED",
}
RUN_STAGES = {
    "OBSERVE", "DIAGNOSE", "HYPOTHESIZE", "PLAN", "EXECUTE", "EVALUATE",
    "QUALITY_GATE", "RELEASE", "MONITOR", "RECOVERY",
}


@dataclass(frozen=True)
class EvolutionRunContext:
    run_id: str
    target_id: str
    track_id: str | None
    adapter_id: str
    adapter_version: str
    contract_version: str
    execution_mode: Literal["COMPOSITE", "GRANULAR"]
    project_id: str | None = None
    session_id: str | None = None
    input: dict[str, Any] = field(default_factory=dict)
    baseline_version: str = ""
    candidate_version: str = ""


@dataclass(frozen=True)
class Observation:
    evidence: list[dict[str, Any]] = field(default_factory=list)
    metrics: list[dict[str, Any]] = field(default_factory=list)
    source_refs: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Diagnosis:
    findings: list[dict[str, Any]] = field(default_factory=list)
    root_causes: list[dict[str, Any]] = field(default_factory=list)
    confidence: float | None = None


@dataclass(frozen=True)
class Hypothesis:
    hypothesis_id: str
    statement: str
    rationale: str = ""
    expected_effect: dict[str, Any] = field(default_factory=dict)
    falsification_criteria: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExperimentPlan:
    plan_id: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    constraints: dict[str, Any] = field(default_factory=dict)
    rollback_plan: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CandidateRef:
    artifact_type: str
    artifact_ref: str
    version: str = ""
    sha256: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EvaluationResult:
    decision: Literal["PASS", "FAIL", "INCONCLUSIVE"]
    metrics: list[dict[str, Any]] = field(default_factory=list)
    benchmark_id: str = ""
    benchmark_version: str = ""
    evaluator_id: str = ""
    evaluator_version: str = ""
    dataset_id: str = ""
    dataset_version: str = ""
    evidence_refs: list[str] = field(default_factory=list)
    rationale: str = ""


@dataclass(frozen=True)
class QualityGateDecision:
    decision: Literal["PASS", "FAIL", "INCONCLUSIVE", "BLOCKED"]
    required_checks: list[str] = field(default_factory=list)
    passed_checks: list[str] = field(default_factory=list)
    failed_checks: list[str] = field(default_factory=list)
    rationale: str = ""


@dataclass(frozen=True)
class ReleaseDecision:
    state: Literal["NOT_REQUESTED", "DEFERRED", "APPROVED", "ACTIVATED", "REJECTED", "ROLLED_BACK"]
    active_before: dict[str, str] = field(default_factory=dict)
    active_after: dict[str, str] = field(default_factory=dict)
    rationale: str = ""


@dataclass(frozen=True)
class RecoveryCheckpoint:
    checkpoint_key: str
    stage_key: str
    payload: dict[str, Any]
    step_id: str | None = None


ProgressEmitter = Callable[[str, dict[str, Any]], None]


@runtime_checkable
class EvolutionAdapter(Protocol):
    """Common adapter identity and target/track compatibility contract."""
    adapter_id: str
    version: str
    execution_mode: Literal["COMPOSITE", "GRANULAR"]

    def supports(self, target_id: str, track_id: str | None) -> bool: ...


@runtime_checkable
class CompositeEvolutionAdapter(EvolutionAdapter, Protocol):
    """Adapter around an existing complete service cycle (P9/P10 first)."""
    def execute(self, context: EvolutionRunContext, emit: ProgressEmitter) -> dict[str, Any]: ...


@runtime_checkable
class GranularEvolutionAdapter(EvolutionAdapter, Protocol):
    """Native adapter whose phases are independently invoked and checkpointed."""
    def observe(self, context: EvolutionRunContext) -> Observation: ...
    def diagnose(self, context: EvolutionRunContext, observation: Observation) -> Diagnosis: ...
    def hypothesize(self, context: EvolutionRunContext, diagnosis: Diagnosis) -> list[Hypothesis]: ...
    def plan(self, context: EvolutionRunContext, hypotheses: list[Hypothesis]) -> ExperimentPlan: ...
    def execute(self, context: EvolutionRunContext, plan: ExperimentPlan, emit: ProgressEmitter) -> list[CandidateRef]: ...
    def evaluate(self, context: EvolutionRunContext, candidates: list[CandidateRef]) -> EvaluationResult: ...


@dataclass(frozen=True)
class AdapterDescriptor:
    adapter_id: str
    version: str
    execution_mode: Literal["COMPOSITE", "GRANULAR"]
    supported_targets: tuple[str, ...] = ()
    supported_tracks: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
