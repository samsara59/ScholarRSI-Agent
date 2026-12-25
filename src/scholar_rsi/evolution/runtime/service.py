"""Run registered adapters, persist their progress and preserve replayable evidence."""
from __future__ import annotations

from .adapter_registry import EvolutionAdapterRegistry
from .contracts import EvolutionRunContext
from scholar_rsi.storage.evolution_run_repository import EvolutionRunRepository

CONTRACT_VERSION = "evolution-runtime/1.0"


class EvolutionRuntimeService:
    def __init__(self, database, *, registry_service=None, adapter_registry=None):
        self.repository = EvolutionRunRepository(database)
        self.registry_service = registry_service
        self.adapters = adapter_registry or EvolutionAdapterRegistry()

    def register_adapter(self, adapter, *, supported_targets=(), supported_tracks=(), capabilities=()):
        return self.adapters.register(
            adapter, supported_targets=supported_targets,
            supported_tracks=supported_tracks, capabilities=capabilities,
        )

    def create_run(self, *, target_id: str, track_id: str | None, adapter_id: str,
                   adapter_version: str, project_id: str | None = None,
                   session_id: str | None = None, idempotency_key: str = "",
                   input_payload: dict | None = None, baseline_version: str = "",
                   candidate_version: str = "") -> dict:
        adapter = self.adapters.get(adapter_id, adapter_version)
        if adapter is None:
            raise KeyError(f"Evolution adapter is not registered: {adapter_id}@{adapter_version}")
        if not adapter.supports(target_id, track_id):
            raise ValueError(f"Adapter does not support target/track: {target_id}/{track_id or '*'}")
        mode = str(adapter.execution_mode).upper()
        if input_payload is not None and not isinstance(input_payload, dict):
            raise ValueError("input_payload must be an object")
        payload = dict(input_payload or {})
        input_validator = getattr(adapter, "validate_input", None)
        if callable(input_validator):
            input_validator(payload)
        fingerprint = self.repository.request_fingerprint(
            target_id=target_id, track_id=track_id, adapter_id=adapter_id,
            adapter_version=adapter_version, contract_version=CONTRACT_VERSION,
            execution_mode=mode, project_id=project_id, session_id=session_id,
            input_payload=payload,
            baseline_version=baseline_version,
            candidate_version=candidate_version,
        )
        run, created = self.repository.create_run(
            target_id=target_id, track_id=track_id, adapter_id=adapter_id,
            adapter_version=adapter_version, contract_version=CONTRACT_VERSION,
            execution_mode=mode, project_id=project_id, session_id=session_id,
            idempotency_key=idempotency_key, request_fingerprint=fingerprint,
            input_payload=payload,
            baseline_version=baseline_version,
            candidate_version=candidate_version,
        )
        run["created"] = created
        return run

    def context(self, run_id: str) -> EvolutionRunContext:
        run = self.repository.get_run(run_id)
        if run is None:
            raise KeyError(f"Evolution run not found: {run_id}")
        return EvolutionRunContext(
            run_id=run["run_id"], target_id=run["target_id"], track_id=run["track_id"],
            adapter_id=run["adapter_id"], adapter_version=run["adapter_version"],
            contract_version=run["contract_version"], execution_mode=run["execution_mode"],
            project_id=run["project_id"], session_id=run["session_id"], input=run["input"],
            baseline_version=run["baseline_version"],
            candidate_version=run["candidate_version"],
        )

    def queue(self, run_id: str):
        return self.repository.transition_run(run_id, "QUEUED")

    def start(self, run_id: str):
        return self.repository.transition_run(run_id, "RUNNING")

    def wait_for_dependency(self, run_id: str, *, current_stage: str = ""):
        return self.repository.transition_run(run_id, "WAITING_DEPENDENCY", current_stage=current_stage)

    def block(self, run_id: str, *, current_stage: str = "", reason: str = ""):
        return self.repository.transition_run(run_id, "BLOCKED", current_stage=current_stage, error_text=reason)

    def fail(self, run_id: str, *, current_stage: str = "", error_text: str):
        return self.repository.transition_run(run_id, "FAILED", current_stage=current_stage, error_text=error_text)

    def complete(self, run_id: str, *, result: dict | None = None):
        return self.repository.transition_run(run_id, "COMPLETED", result=result or {})

    def cancel(self, run_id: str, *, reason: str = ""):
        return self.repository.transition_run(run_id, "CANCELLED", error_text=reason)

    def require_recovery(self, run_id: str, *, reason: str = ""):
        return self.repository.transition_run(run_id, "RECOVERY_REQUIRED", error_text=reason)

    def resume(self, run_id: str):
        run = self.repository.get_run(run_id)
        if run is None:
            raise KeyError(f"Evolution run not found: {run_id}")
        if run["status"] not in {"BLOCKED", "RECOVERY_REQUIRED", "WAITING_DEPENDENCY"}:
            raise ValueError(f"Run cannot be resumed from status: {run['status']}")
        return self.repository.transition_run(run_id, "QUEUED")

    def start_step(self, run_id: str, stage_key: str, **kwargs):
        return self.repository.start_step(run_id, stage_key, **kwargs)

    def finish_step(self, step_id: str, status: str, **kwargs):
        return self.repository.finish_step(step_id, status, **kwargs)

    def save_checkpoint(self, run_id: str, **kwargs):
        return self.repository.save_checkpoint(run_id, **kwargs)

    def latest_checkpoint(self, run_id: str):
        return self.repository.latest_checkpoint(run_id)

    def record_metric(self, run_id: str, **kwargs):
        return self.repository.record_metric(run_id, **kwargs)

    def record_artifact(self, run_id: str, **kwargs):
        return self.repository.record_artifact(run_id, **kwargs)

    def get_run(self, run_id: str):
        return self.repository.get_run(run_id)

    def list_runs(self, **kwargs):
        return self.repository.list_runs(**kwargs)

    def list_steps(self, run_id: str):
        return self.repository.list_steps(run_id)

    def list_artifacts(self, run_id: str):
        return self.repository.list_artifacts(run_id)

    def recovery_plan(self, run_id: str):
        return self.repository.recovery_plan(run_id)

    def list_metrics(self, **kwargs):
        return self.repository.list_metrics(**kwargs)

    def execute_composite(self, run_id: str, *, progress_callback=None) -> dict:
        """Execute a COMPOSITE adapter under a durable Runtime Run.

        Retry permission comes only from the adapter's explicit idempotency
        contract. A successfully finished EXECUTE step is never re-executed:
        after a crash between step completion and Run completion, its durable
        output is used to finish the parent Run. A failed non-idempotent step
        remains blocked for reconciliation rather than being replayed.
        """
        run = self.repository.get_run(run_id)
        if run is None:
            raise KeyError(f"Evolution run not found: {run_id}")
        if run["execution_mode"] != "COMPOSITE":
            raise ValueError("execute_composite only accepts COMPOSITE adapters")
        if run["status"] == "COMPLETED":
            return {"run": run, "result": run.get("result") or {}, "replayed": True}

        if run["status"] == "CREATED":
            self.queue(run_id)
            self.start(run_id)
        elif run["status"] == "QUEUED":
            self.start(run_id)
        elif run["status"] in {"BLOCKED", "RECOVERY_REQUIRED", "WAITING_DEPENDENCY"}:
            plan = self.recovery_plan(run_id)
            if (
                plan["process_state_check_required"]
                or plan["compensation_required"]
                or plan["manual_reconciliation_required"]
            ):
                raise ValueError(
                    "Composite Run requires explicit recovery reconciliation; "
                    "automatic replay is not permitted"
                )
            if not plan["automatic_retry_permitted"]:
                raise ValueError("Composite Run recovery plan does not permit automatic retry")
            self.resume(run_id)
            self.start(run_id)
        else:
            raise ValueError(
                f"Composite Run cannot execute from status {run['status']}; "
                "reconcile or create a new idempotency key"
            )

        # If the adapter already finished and only the parent Run commit was
        # interrupted, reuse the durable step output. Never call the domain
        # service a second time in this state.
        prior_steps = [
            item for item in self.list_steps(run_id)
            if item["stage_key"] == "EXECUTE"
        ]
        latest_step = prior_steps[-1] if prior_steps else None
        if latest_step is not None and latest_step["status"] == "SUCCEEDED":
            saved_result = (latest_step.get("output") or {}).get("result")
            if not isinstance(saved_result, dict):
                self.require_recovery(
                    run_id,
                    reason="composite_step_succeeded_without_durable_result",
                )
                raise ValueError(
                    "Composite EXECUTE step succeeded but has no durable result; "
                    "manual reconciliation is required"
                )
            try:
                completed = self.complete(run_id, result=saved_result)
            except Exception as exc:
                try:
                    self.require_recovery(
                        run_id,
                        reason=f"composite_run_commit_interrupted:{type(exc).__name__}:{exc}",
                    )
                except Exception:
                    pass
                raise
            return {
                "run": completed,
                "result": saved_result,
                "replayed": True,
                "recovered_from_step": latest_step["step_id"],
            }

        adapter = self.adapters.get(run["adapter_id"], run["adapter_version"])
        if adapter is None:
            self.block(run_id, current_stage="EXECUTE", reason="registered_adapter_missing")
            raise KeyError(
                f"Evolution adapter is not registered: "
                f"{run['adapter_id']}@{run['adapter_version']}"
            )
        idempotent = bool(getattr(adapter, "idempotent_execution", False))
        step = self.start_step(
            run_id,
            "EXECUTE",
            input_payload={
                "adapter_id": run["adapter_id"],
                "adapter_version": run["adapter_version"],
            },
            idempotent=idempotent,
        )

        def emit(stage: str, payload: dict):
            if progress_callback is not None:
                progress_callback(str(stage), dict(payload or {}))

        try:
            raw = adapter.execute(self.context(run_id), emit)
            if not isinstance(raw, dict):
                raise TypeError("COMPOSITE adapter must return a dictionary")
            result = dict(raw)
            artifacts = result.pop("artifacts", []) or []
            metrics = result.pop("metrics", []) or []
            for item in artifacts:
                self.record_artifact(run_id, **dict(item))
            for item in metrics:
                self.record_metric(run_id, **dict(item))
            self.finish_step(
                step["step_id"],
                "SUCCEEDED",
                output_payload={
                    "result": result,
                    "artifact_count": len(artifacts),
                    "metric_count": len(metrics),
                },
            )
            try:
                completed = self.complete(run_id, result=result)
            except Exception as exc:
                # The EXECUTE output is already durable. Preserve SUCCEEDED and
                # let the next invocation commit the parent Run from that output.
                try:
                    self.require_recovery(
                        run_id,
                        reason=f"composite_run_commit_interrupted:{type(exc).__name__}:{exc}",
                    )
                except Exception:
                    pass
                raise
            return {"run": completed, "result": result, "replayed": False}
        except Exception as exc:
            # Do not rewrite a successful step as FAILED if only the parent Run
            # transition failed. A still-running step is failed conservatively;
            # its idempotency flag determines whether retry is ever permitted.
            try:
                current_step = next(
                    item for item in self.list_steps(run_id)
                    if item["step_id"] == step["step_id"]
                )
                if current_step["status"] == "RUNNING":
                    self.finish_step(
                        step["step_id"],
                        "FAILED",
                        error_text=f"{type(exc).__name__}: {exc}",
                    )
            except Exception:
                pass
            try:
                current_run = self.repository.get_run(run_id)
                if current_run and current_run["status"] == "RUNNING":
                    self.require_recovery(
                        run_id,
                        reason=f"composite_execution_interrupted:{type(exc).__name__}:{exc}",
                    )
            except Exception:
                pass
            raise
