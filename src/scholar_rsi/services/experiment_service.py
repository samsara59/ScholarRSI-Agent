"""Persist research protocols and preserve historical plan artifacts."""

import hashlib
import json

from scholar_rsi.storage.experiment_repository import ExperimentRepository


def _canonical_hash(value: dict) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ExperimentService:
    def __init__(self, database, projects, artifacts):
        self.projects = projects
        self.artifacts = artifacts
        self.repository = ExperimentRepository(database)
        self.migrate_legacy_plans()

    def migrate_legacy_plans(self) -> int:
        """Additively index legacy P1 experiment_plan artifacts as P6 protocols."""
        migrated = 0
        project_ids: list[str | None] = [project["id"] for project in self.projects.list()]
        project_ids.append(None)
        for project_id in project_ids:
            for artifact in self.artifacts.list(
                project_id=project_id,
                artifact_type="experiment_plan",
                include_archived=False,
                limit=5000,
            ):
                payload = dict(artifact.get("payload") or {})
                if not payload.get("name") and artifact.get("title"):
                    payload["name"] = artifact["title"]
                title = str(payload.get("name") or artifact.get("title") or "Legacy experiment")
                hypothesis = str(payload.get("hypothesis") or "历史实验计划未记录可证伪假设")
                protocol = self._normalize_protocol(payload)
                protocol_hash = _canonical_hash(protocol)
                existing = self.repository.register_legacy_protocol(
                    artifact_id=artifact["id"],
                    project_id=project_id,
                    title=title,
                    hypothesis=hypothesis,
                    protocol=protocol,
                    protocol_hash=protocol_hash,
                )
                if existing:
                    migrated += 1
        return migrated

    @staticmethod
    def _normalize_protocol(data: dict) -> dict:
        metrics = data.get("metrics", [])
        if isinstance(metrics, str):
            metrics = [item.strip() for item in metrics.replace("，", ",").split(",") if item.strip()]
        if not isinstance(metrics, list):
            metrics = []
        result = {
            k: str(data.get(k, "")).strip() for k in ("name", "hypothesis", "method", "dataset", "notes")
        }
        if data.get("idea_id"):
            result["idea_id"] = str(data["idea_id"])
        result["metrics"] = [str(item).strip() for item in metrics if str(item).strip()]
        return result

    def create_protocol(self, project_id: str | None, data: dict) -> dict:
        protocol = self._normalize_protocol(data)
        if not protocol["name"]:
            raise ValueError("实验名称不能为空")
        if not protocol["hypothesis"]:
            raise ValueError("研究假设不能为空")
        protocol_hash = _canonical_hash(protocol)
        return self.repository.create_protocol(
            project_id=project_id,
            title=protocol["name"],
            hypothesis=protocol["hypothesis"],
            protocol=protocol,
            protocol_hash=protocol_hash,
            artifact_payload={
                **protocol,
                "protocol_hash": protocol_hash,
                "status": "PLANNED_NOT_EXECUTED",
            },
        )

    def list_protocols(self, project_id: str | None) -> list[dict]:
        return self.repository.list_protocols(project_id)

    def get_protocol(self, protocol_id: str) -> dict | None:
        return self.repository.get_protocol(protocol_id)
