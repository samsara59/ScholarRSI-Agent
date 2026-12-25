"""Schedule local observations and persist runs through the evolution runtime."""

import json
from threading import RLock

from scholar_rsi.adapters.codex import fingerprint
from .rsi_independent_evaluator import clean


class SystemOrchestratorService:
    def __init__(self, runtime):
        self.runtime = runtime
        self._lock = RLock()

    def _run(self, project_id, payload):
        rt = self.runtime
        adapter = rt.p9_prompt_adapter
        target = rt.evolution_targets.get_target("scholar.critic")
        if target["lifecycle_status"] != "ACTIVE":
            raise ValueError("论文经验自动进化已暂停")
        key = fingerprint(json.dumps([project_id, payload], sort_keys=True, ensure_ascii=False))
        with self._lock:
            run = rt.evolution_runtime.create_run(
                target_id="scholar.critic",
                track_id="prompt",
                project_id=project_id,
                adapter_id=adapter.adapter_id,
                adapter_version=adapter.version,
                idempotency_key="lesson-" + key,
                input_payload=payload,
            )
            return rt.evolution_runtime.execute_composite(run["run_id"])["result"]

    def autonomous_scheduler_tick(self, project_id):
        """Called on confirmed reviews. No model call, no automatic publication."""
        rt = self.runtime
        if not rt.settings.get("lessons.auto", True) or not project_id:
            return []
        if rt.evolution_targets.get_target("scholar.critic")["lifecycle_status"] != "ACTIVE":
            return []
        if "cross-paper-lessons" in rt.settings.get("skills.off", []):
            return []
        results = []
        # One active suggestion per topic and project. Changing a reply, or adding a
        # third study, must not reset a reviewed decision or spawn another checklist.
        previous = rt.system_rsi.list_candidates()
        for category, by_family in rt.system_rsi.observe(project_id, rt.default_workspace_id).items():
            seen = set()
            sources = []
            for evidence in sorted(by_family.values(), key=lambda item: item["id"]):
                text = clean(evidence["text"])
                if text and text not in seen:
                    sources.append(evidence)
                    seen.add(text)
            if len(sources) < 2:
                continue
            if any(
                item["project_id"] == project_id
                and item["change"].get("topic") == category
                and not item.get("invalid")
                for item in previous
            ):
                continue
            if any(
                r["change"].get("topic") == category
                and not r.get("invalid")
                and set(x["id"] for x in sources) == set(s["id"] for s in r["change"]["sources"])
                for r in previous
            ):
                continue
            results.append(self._run(project_id, {"category": category, "sources": sources}))
        return results

    def propose(self, sources, proposal):
        return self._run(None, {"sources": sources, "proposal": proposal})
