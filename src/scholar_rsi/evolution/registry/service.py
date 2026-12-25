"""Dynamic target registry, track bindings and dependency impact analysis.

This registry describes *what* may evolve. It deliberately does not execute
RSI loops; the shared Evolution Runtime is introduced in M3.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Any

from scholar_rsi.storage.evolution_target_repository import EvolutionTargetRepository

_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
_INTEGRATION = {"DECLARED", "ADAPTER_READY", "CONNECTED", "OPERATIONAL", "BLOCKED"}
_LIFECYCLE = {"ACTIVE", "PAUSED", "RETIRED"}
_TRACK_INTEGRATION = _INTEGRATION | {"PLANNED"}


def _require_id(value: str, field: str) -> str:
    text = str(value or "").strip()
    if not _ID_RE.fullmatch(text):
        raise ValueError(f"{field} 必须是小写 namespaced ID: {text!r}")
    return text


def _string_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field} 必须是字符串列表")
    result = []
    for item in value:
        text = str(item or "").strip()
        if not text:
            raise ValueError(f"{field} 不允许空项")
        if text not in result:
            result.append(text)
    return result


def _dict(value: Any, field: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{field} 必须是对象")
    return value


class EvolutionTargetRegistryService:
    """Register arbitrary evolution targets without fixed levels or domains."""

    def __init__(self, database):
        self.repository = EvolutionTargetRepository(database)

    def register_target(
        self, *, target_id, target_type, display_name, description="",
        owner_module="", lifecycle_status="ACTIVE", integration_status="DECLARED",
        workspace_key="", benchmark_key="", evaluator_key="",
        allowed_strategies=None, release_policy=None, metadata=None,
    ) -> dict:
        target_id = _require_id(target_id, "target_id")
        target_type = str(target_type or "").strip().upper()
        display_name = str(display_name or "").strip()
        if not target_type or len(target_type) > 64:
            raise ValueError("target_type 不能为空且长度不能超过 64")
        if not display_name or len(display_name) > 160:
            raise ValueError("display_name 不能为空且长度不能超过 160")
        lifecycle_status = str(lifecycle_status or "ACTIVE").upper()
        integration_status = str(integration_status or "DECLARED").upper()
        if lifecycle_status not in _LIFECYCLE:
            raise ValueError(f"不支持的 lifecycle_status: {lifecycle_status}")
        if integration_status not in _INTEGRATION:
            raise ValueError(f"不支持的 integration_status: {integration_status}")
        item = {
            "target_id": target_id,
            "target_type": target_type,
            "display_name": display_name,
            "description": str(description or ""),
            "owner_module": str(owner_module or ""),
            "lifecycle_status": lifecycle_status,
            "integration_status": integration_status,
            "workspace_key": str(workspace_key or ""),
            "benchmark_key": str(benchmark_key or ""),
            "evaluator_key": str(evaluator_key or ""),
            "allowed_strategies": _string_list(allowed_strategies, "allowed_strategies"),
            "release_policy": _dict(release_policy, "release_policy"),
            "metadata": _dict(metadata, "metadata"),
        }
        self.repository.register_target(item)
        return self.get_target(target_id)

    def update_target(self, target_id: str, **changes) -> dict | None:
        target_id = _require_id(target_id, "target_id")
        if "lifecycle_status" in changes:
            status = str(changes["lifecycle_status"]).upper()
            if status not in _LIFECYCLE:
                raise ValueError(f"不支持的 lifecycle_status: {status}")
            if status == "RETIRED":
                lifecycle_by_id = {
                    item["target_id"]: item["lifecycle_status"]
                    for item in self.repository.list_targets(include_retired=True)
                }
                dependents = [
                    edge["target_id"] for edge in self.repository.list_dependency_edges()
                    if edge["depends_on_target_id"] == target_id
                    and lifecycle_by_id.get(edge["target_id"]) in {"ACTIVE", "PAUSED"}
                ]
                if dependents:
                    raise ValueError(
                        "目标仍被其他目标依赖，不能直接退役: " + ", ".join(sorted(set(dependents)))
                    )
            changes["lifecycle_status"] = status
        if "integration_status" in changes:
            status = str(changes["integration_status"]).upper()
            if status not in _INTEGRATION:
                raise ValueError(f"不支持的 integration_status: {status}")
            changes["integration_status"] = status
        for key in ("display_name", "target_type"):
            if key in changes:
                value = str(changes[key] or "").strip()
                if not value:
                    raise ValueError(f"{key} 不能为空")
                changes[key] = value.upper() if key == "target_type" else value
        if "allowed_strategies" in changes:
            changes["allowed_strategies"] = _string_list(changes["allowed_strategies"], "allowed_strategies")
        for key in ("release_policy", "metadata"):
            if key in changes:
                changes[key] = _dict(changes[key], key)
        return self.repository.update_target(target_id, changes)

    def register_track(
        self, target_id: str, *, track_id, track_type, display_name,
        integration_status="DECLARED", benchmark_key="", evaluator_key="",
        allowed_strategies=None, metadata=None,
    ) -> dict:
        target_id = _require_id(target_id, "target_id")
        track_id = _require_id(track_id, "track_id")
        track_type = str(track_type or "").strip().upper()
        display_name = str(display_name or "").strip()
        integration_status = str(integration_status or "DECLARED").upper()
        target = self.repository.get_target(target_id)
        if not target:
            raise KeyError(f"目标不存在: {target_id}")
        if target["lifecycle_status"] == "RETIRED":
            raise ValueError(f"已退役目标不能新增轨道: {target_id}")
        if target["lifecycle_status"] == "PAUSED" and integration_status in {"CONNECTED", "OPERATIONAL"}:
            raise ValueError(f"暂停目标不能注册已连接或可运行轨道: {target_id}")
        if not track_type or not display_name:
            raise ValueError("track_type 和 display_name 不能为空")
        if integration_status not in _TRACK_INTEGRATION:
            raise ValueError(f"不支持的 track integration_status: {integration_status}")
        item = {
            "track_id": track_id,
            "track_type": track_type,
            "display_name": display_name,
            "integration_status": integration_status,
            "benchmark_key": str(benchmark_key or ""),
            "evaluator_key": str(evaluator_key or ""),
            "allowed_strategies": _string_list(allowed_strategies, "allowed_strategies"),
            "metadata": _dict(metadata, "metadata"),
        }
        self.repository.register_track(target_id, item)
        return next(
            track for target in self.repository.list_targets(include_retired=True)
            if target["target_id"] == target_id
            for track in target["tracks"] if track["track_id"] == track_id
        )

    def register_binding(
        self, target_id: str, *, binding_type, binding_key,
        binding_status="ACTIVE", config=None,
    ) -> dict:
        target_id = _require_id(target_id, "target_id")
        target = self.repository.get_target(target_id)
        if not target:
            raise KeyError(f"目标不存在: {target_id}")
        binding_type = str(binding_type or "").strip().upper()
        binding_key = str(binding_key or "").strip()
        binding_status = str(binding_status or "ACTIVE").upper()
        if not binding_type or not binding_key:
            raise ValueError("binding_type 和 binding_key 不能为空")
        if binding_status not in {"ACTIVE", "DISABLED"}:
            raise ValueError(f"不支持的 binding_status: {binding_status}")
        normalized_config = _dict(config, "config")

        if target["lifecycle_status"] == "RETIRED":
            raise ValueError(f"已退役目标不能新增或激活绑定: {target_id}")
        if target["lifecycle_status"] == "PAUSED" and binding_status == "ACTIVE":
            raise ValueError(f"暂停目标不能新增或激活活动绑定: {target_id}")

        existing = self.repository.get_target_binding(target_id, binding_type, binding_key)
        if existing is not None:
            if existing.get("config", {}) != normalized_config:
                raise ValueError(
                    f"绑定定义冲突: {target_id}/{binding_type}/{binding_key}；"
                    "请先使用专门的配置更新流程"
                )
            if existing["binding_status"] != binding_status:
                return self.set_binding_status(
                    target_id, binding_type, binding_key, binding_status
                )
            return existing

        existing_global = self.repository.get_binding(binding_type, binding_key)
        if existing_global and existing_global.get("target_id") != target_id and binding_status == "ACTIVE":
            raise ValueError(f"活动绑定已被其他目标占用: {binding_type}/{binding_key}")
        try:
            self.repository.register_binding(target_id, {
                "binding_type": binding_type,
                "binding_key": binding_key,
                "binding_status": binding_status,
                "config": normalized_config,
            })
        except Exception as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise ValueError(f"活动绑定已被其他目标占用: {binding_type}/{binding_key}") from exc
            raise
        actual = self.repository.get_target_binding(target_id, binding_type, binding_key)
        if actual is None:
            raise RuntimeError(
                f"绑定写入后无法从数据库读取: {target_id}/{binding_type}/{binding_key}"
            )
        return actual

    def set_binding_status(
        self, target_id: str, binding_type: str, binding_key: str, status: str
    ) -> dict:
        target_id = _require_id(target_id, "target_id")
        binding_type = str(binding_type or "").strip().upper()
        binding_key = str(binding_key or "").strip()
        status = str(status or "").strip().upper()
        if not binding_type or not binding_key:
            raise ValueError("binding_type 和 binding_key 不能为空")
        if status not in {"ACTIVE", "DISABLED"}:
            raise ValueError(f"不支持的 binding_status: {status}")
        target = self.repository.get_target(target_id)
        if not target:
            raise KeyError(f"目标不存在: {target_id}")
        if status == "ACTIVE" and target["lifecycle_status"] != "ACTIVE":
            raise ValueError(
                f"{target['lifecycle_status']} 目标不能激活绑定: {target_id}"
            )
        try:
            result = self.repository.set_binding_status(
                target_id, binding_type, binding_key, status
            )
        except Exception as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise ValueError(f"活动绑定已被其他目标占用: {binding_type}/{binding_key}") from exc
            raise
        if result is None:
            raise RuntimeError("绑定状态更新后未能读取数据库记录")
        return result

    def get_target_binding(self, target_id: str, binding_type: str, binding_key: str):
        target_id = _require_id(target_id, "target_id")
        return self.repository.get_target_binding(
            target_id, str(binding_type or "").upper(), str(binding_key or "")
        )

    def set_dependencies(self, target_id: str, dependencies: list[dict]) -> list[dict]:
        target_id = _require_id(target_id, "target_id")
        target = self.repository.get_target(target_id)
        if not target:
            raise KeyError(f"目标不存在: {target_id}")
        if target["lifecycle_status"] == "RETIRED":
            raise ValueError(f"已退役目标不能修改依赖: {target_id}")
        if not isinstance(dependencies, list):
            raise ValueError("dependencies 必须是列表")
        normalized = []
        for dep in dependencies:
            if not isinstance(dep, dict):
                raise ValueError("每条 dependency 必须是对象")
            dep_id = _require_id(dep.get("depends_on_target_id"), "depends_on_target_id")
            if dep_id == target_id:
                raise ValueError("目标不能依赖自身")
            dependency_target = self.repository.get_target(dep_id)
            if not dependency_target:
                raise KeyError(f"依赖目标不存在: {dep_id}")
            if dependency_target.get("lifecycle_status") == "RETIRED":
                raise ValueError(f"不能依赖已退役目标: {dep_id}")
            normalized.append({
                "depends_on_target_id": dep_id,
                "dependency_type": str(dep.get("dependency_type") or "REQUIRES").upper(),
                "impact_policy": _dict(dep.get("impact_policy"), "impact_policy"),
            })
        # Validate the proposed graph before writing anything.
        edges = [edge for edge in self.repository.list_dependency_edges() if edge["target_id"] != target_id]
        edges.extend({"target_id": target_id, **item} for item in normalized)
        self._assert_acyclic(edges)
        self.repository.replace_dependencies(target_id, normalized)
        target = next(
            item for item in self.repository.list_targets(include_retired=True)
            if item["target_id"] == target_id
        )
        return target["dependencies"]

    @staticmethod
    def _assert_acyclic(edges: list[dict]) -> None:
        adjacency: dict[str, list[str]] = defaultdict(list)
        for edge in edges:
            adjacency[str(edge["target_id"])].append(str(edge["depends_on_target_id"]))
        visiting, visited = set(), set()

        def visit(node):
            if node in visiting:
                raise ValueError(f"目标依赖图存在循环: {node}")
            if node in visited:
                return
            visiting.add(node)
            for child in adjacency.get(node, []):
                visit(child)
            visiting.remove(node)
            visited.add(node)

        for node in list(adjacency):
            visit(node)

    def dependency_graph(self) -> dict:
        targets = self.repository.list_targets(include_retired=False)
        known = {item["target_id"] for item in targets}
        edges = [
            edge for edge in self.repository.list_dependency_edges()
            if edge["target_id"] in known and edge["depends_on_target_id"] in known
        ]
        self._assert_acyclic(edges)
        nodes = [{
            "target_id": item["target_id"],
            "display_name": item["display_name"],
            "lifecycle_status": item["lifecycle_status"],
            "integration_status": item["integration_status"],
        } for item in targets]
        adjacency: dict[str, list[str]] = defaultdict(list)
        indegree = {item["target_id"]: 0 for item in targets}
        for edge in edges:
            source = edge["depends_on_target_id"]
            dependent = edge["target_id"]
            adjacency[source].append(dependent)
            indegree[dependent] += 1
        queue = deque(sorted(node for node, degree in indegree.items() if degree == 0))
        order = []
        while queue:
            node = queue.popleft()
            order.append(node)
            for dependent in sorted(adjacency.get(node, [])):
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    queue.append(dependent)
        return {"nodes": nodes, "edges": edges, "topological_order": order}

    def impact_closure_details(self, target_id: str) -> dict:
        target_id = _require_id(target_id, "target_id")
        all_targets = {
            item["target_id"]: item
            for item in self.repository.list_targets(include_retired=True)
        }
        if target_id not in all_targets:
            raise KeyError(f"目标不存在: {target_id}")
        reverse: dict[str, set[str]] = defaultdict(set)
        for edge in self.repository.list_dependency_edges():
            reverse[edge["depends_on_target_id"]].add(edge["target_id"])
        found, queue = set(), deque([target_id])
        while queue:
            current = queue.popleft()
            for dependent in reverse.get(current, set()):
                if dependent not in found:
                    found.add(dependent)
                    queue.append(dependent)
        active = sorted(
            item for item in found
            if all_targets[item]["lifecycle_status"] == "ACTIVE"
        )
        paused = sorted(
            item for item in found
            if all_targets[item]["lifecycle_status"] == "PAUSED"
        )
        historical = sorted(
            item for item in found
            if all_targets[item]["lifecycle_status"] == "RETIRED"
        )
        return {
            "target_id": target_id,
            "active_dependents": active,
            "paused_dependents": paused,
            "historical_dependents": historical,
        }

    def impact_closure(self, target_id: str) -> list[str]:
        """Return ACTIVE and PAUSED dependents requiring operational impact review."""
        details = self.impact_closure_details(target_id)
        return sorted(details["active_dependents"] + details["paused_dependents"])

    def list_targets(self, include_retired: bool = False) -> list[dict]:
        return self.repository.list_targets(include_retired=include_retired)

    def get_target(self, target_id: str) -> dict | None:
        target_id = _require_id(target_id, "target_id")
        targets = self.repository.list_targets(include_retired=True)
        return next((item for item in targets if item["target_id"] == target_id), None)

    def resolve_binding(self, binding_type: str, binding_key: str) -> dict | None:
        return self.repository.get_binding(str(binding_type).upper(), str(binding_key))

    def validate_registry(self) -> dict:
        targets = self.repository.list_targets(include_retired=True)
        edges = self.repository.list_dependency_edges()
        self._assert_acyclic(edges)
        known = {item["target_id"] for item in targets}
        dangling = [edge for edge in edges if edge["target_id"] not in known or edge["depends_on_target_id"] not in known]
        return {
            "target_count": len(targets),
            "dependency_count": len(edges),
            "dangling_dependency_count": len(dangling),
            "acyclic": True,
            "valid": not dangling,
        }

    def bootstrap_builtin_targets(self) -> dict:
        """Keep installed states and historical runs. New workspaces evolve review guidance."""
        target_id = "scholar.critic"
        target = self.get_target(target_id)
        created = target is None
        if created:
            self.register_target(
                target_id=target_id, target_type="AGENT", display_name="论文审阅与经验",
                owner_module="scholar_rsi.services.system_rsi_service",
                description="从多项独立研究提取可撤回的审稿经验",
                integration_status="CONNECTED", workspace_key="lessons",
                release_policy={"auto_release": False, "requires_confirmation": True},
            )
            target = self.get_target(target_id)
        tracks = {row["track_id"] for row in target["tracks"]}
        bindings = {(b["binding_type"], b["binding_key"]) for b in target["bindings"]}
        add_track = "prompt" not in tracks and target["lifecycle_status"] == "ACTIVE"
        if add_track:
            self.register_track(target_id, track_id="prompt", track_type="PROMPT",
                                display_name="跨论文经验", integration_status="CONNECTED")
        add_binding = ("SERVICE", "system_rsi") not in bindings and target["lifecycle_status"] == "ACTIVE"
        if add_binding:
            self.register_binding(target_id, binding_type="SERVICE", binding_key="system_rsi")
        return {"target_created": int(created), "tracks_created": int(add_track),
                "bindings_created": int(add_binding), "target": self.get_target(target_id)}
