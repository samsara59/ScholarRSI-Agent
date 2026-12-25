"""Public Evolution Runtime contracts and lifecycle service."""
from .adapter_registry import EvolutionAdapterRegistry
from .contracts import (
    AdapterDescriptor, CandidateRef, CompositeEvolutionAdapter, Diagnosis,
    EvaluationResult, EvolutionAdapter, EvolutionRunContext, ExperimentPlan,
    GranularEvolutionAdapter, Hypothesis, Observation, QualityGateDecision,
    RecoveryCheckpoint, ReleaseDecision,
)
from .service import CONTRACT_VERSION, EvolutionRuntimeService

__all__ = [
    "AdapterDescriptor", "CandidateRef", "CompositeEvolutionAdapter", "Diagnosis",
    "EvaluationResult", "EvolutionAdapter", "EvolutionAdapterRegistry",
    "EvolutionRunContext", "EvolutionRuntimeService", "ExperimentPlan",
    "GranularEvolutionAdapter", "Hypothesis", "Observation",
    "QualityGateDecision", "RecoveryCheckpoint", "ReleaseDecision",
    "CONTRACT_VERSION",
]
