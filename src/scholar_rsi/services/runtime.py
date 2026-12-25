"""Manage the local research library and its installed schema."""

from __future__ import annotations

from pathlib import Path
import re

from scholar_rsi.storage import (
    ArtifactRepository, BackupService, Database, EventRepository,
    MemoryRepository, ProjectRepository, SessionRepository,
    SettingsRepository, SnapshotRepository, TaskRunRepository, MemoryConflictRepository,
)
from .context_service import ContextService
from .literature_service import LiteratureService
from .rag_service import RAGService
from .idea_service import IdeaService
from .experiment_service import ExperimentService
from .critic_service import CriticService
from .manuscript_service import ManuscriptService
from .system_rsi_service import SystemRSIService
from .prompt_registry import PromptRegistry
from .annotation_intake_service import AnnotationIntakeService


class P2Runtime:
    def __init__(self, database_path: str | Path, backup_dir: str | Path | None = None):
        database_path = Path(database_path).expanduser().resolve()
        database_preexisted = database_path.is_file() and database_path.stat().st_size > 0
        if database_path.parent.name == "core" and database_path.parent.parent.name == "data":
            self.project_root = database_path.parent.parent.parent
        else:
            self.project_root = database_path.parent.parent
        self.database = Database(database_path)
        self.critic = CriticService(self.database)
        self.literature = LiteratureService(self.database, self.project_root)
        self.rag = RAGService(self.database, self.literature.repository)
        self.ideas = IdeaService(self.database, self.rag)
        self.legacy_ideas_migrated = self.ideas.migrate_legacy_artifacts()
        self.projects = ProjectRepository(self.database)
        self.sessions = SessionRepository(self.database)
        self.memories = MemoryRepository(self.database)
        self.artifacts = ArtifactRepository(self.database)
        self.events = EventRepository(self.database)
        self.snapshots = SnapshotRepository(self.database)
        self.settings = SettingsRepository(self.database)
        self.task_runs = TaskRunRepository(self.database)
        self.memory_conflicts = MemoryConflictRepository(self.database)
        self.experiments = ExperimentService(self.database, self.projects, self.artifacts)
        self.backups = BackupService(
            self.database,
            backup_dir or (Path(database_path).resolve().parent / "backups"),
        )
        self.context = ContextService(
            self.projects, self.sessions, self.memories,
            self.artifacts, self.events, self.snapshots,
        )
        self.startup_backup = self.backups.backup_if_due() if database_preexisted else None

        from scholar_rsi.evolution import EvolutionRuntimeService, EvolutionTargetRegistryService
        from scholar_rsi.evolution.adapters import P9PromptEvolutionAdapter
        from .orchestrator_service import SystemOrchestratorService

        self.evolution_targets = EvolutionTargetRegistryService(self.database)
        self.evolution_target_bootstrap = self.evolution_targets.bootstrap_builtin_targets()
        self.evolution_runtime = EvolutionRuntimeService(self.database, registry_service=self.evolution_targets)
        self.system_rsi = SystemRSIService(self.database)
        self.p9_prompt_adapter = P9PromptEvolutionAdapter(self.system_rsi)
        self.evolution_runtime.register_adapter(
            self.p9_prompt_adapter, supported_targets=("scholar.critic",),
            supported_tracks=("prompt",), capabilities=("cross-paper-lessons", "feedback", "rollback"),
        )
        self.orchestrator = SystemOrchestratorService(self)
        self.prompt_registry = PromptRegistry(self.database)
        self.literature.prompt_registry = self.prompt_registry
        self.critic.prompt_registry = self.prompt_registry

        # P7 Manuscript Service
        self.manuscripts = ManuscriptService(
            self.database,
            self.literature.repository,
            self.rag,
            self.critic,
        )
        self.manuscripts.prompt_registry = self.prompt_registry
        self.annotation_intake = AnnotationIntakeService(self.database, auto_sync=True)

        # Migrate old P2 manuscript_version artifacts.
        # Legacy records are preserved.
        self.legacy_manuscripts_migrated = (
            self.manuscripts.migrate_legacy_artifacts()
        )
        # A permanent Inbox workspace means first-time imports never require
        # the user to invent a project name. Existing projects and their data
        # are preserved; the current valid project remains active.
        self.default_workspace = self.ensure_default_workspace()
        self.default_workspace_id = self.default_workspace["id"]

        self.active_project_id: str | None = self.settings.get("active_project_id")
        active_record = self.projects.get(self.active_project_id) if self.active_project_id else None
        active_was_explicitly_selected = bool(
            self.settings.get("active_project_explicit", False)
        )
        if self.active_project_id and (
            not active_record or active_record.get("status") != "ACTIVE"
        ):
            self.active_project_id = None
        # Upgrade older installations that persisted a temporary/test project
        # before the default Inbox concept existed. Once the user explicitly
        # chooses a real project, that choice is persisted across restarts.
        if not self.active_project_id or not active_was_explicitly_selected:
            self.active_project_id = self.default_workspace_id
            self.settings.set("active_project_id", self.active_project_id)
            self.settings.set("active_project_explicit", False)
        self.session_id: str | None = None
        self.recovery_context: dict | None = None
        self._session_opened = False

    @staticmethod
    def library_path(root: Path) -> Path:
        # A split installation keeps the database and its managed files under
        # ScholarRSI-Data/data. Never create an empty library over an existing one.
        database = root / "data" / "core" / "scholar_rsi.sqlite3"
        split = root / "ScholarRSI-Data" / "data" / "core" / database.name
        if not database.exists() and split.is_file():
            database = split
        return database

    @classmethod
    def from_project_root(cls, project_root: str | Path | None = None) -> "P2Runtime":
        root = Path(project_root or Path(__file__).resolve().parents[3]).resolve()
        database = cls.library_path(root)
        runtime = cls(database, database.parent / "backups")
        runtime.code_root = root
        return runtime

    def ensure_default_workspace(self) -> dict:
        """Return the stable default import workspace, creating it once.

        The workspace is a normal project so existing project-scoped P3-P11
        repositories continue to work without a schema migration.
        """
        saved_id = self.settings.get("default_workspace_project_id")
        if saved_id:
            saved = self.projects.get(saved_id)
            if saved and saved.get("status") == "ACTIVE":
                return saved
        for project in self.projects.list():
            if project.get("slug", "").startswith("default-research-inbox-"):
                self.settings.set("default_workspace_project_id", project["id"])
                return project
        project = self.projects.create(
            "默认导入区",
            "ScholarRSI 自动导入工作区。未完成项目归属识别的论文、批注和资料先进入这里；不会自动标记为人工确认。",
        )
        self.settings.set("default_workspace_project_id", project["id"])
        # Replace the generated slug with a reserved, deterministic prefix.
        # The UUID suffix keeps the existing unique-slug contract intact.
        with self.database.transaction() as conn:
            conn.execute(
                "UPDATE projects SET slug=? WHERE id=?",
                (f"default-research-inbox-{project['id'][:8]}", project["id"]),
            )
        return self.projects.get(project["id"])

    def open_session(self) -> str:
        if self._session_opened and self.session_id:
            self.sessions.touch(self.session_id)
            return self.session_id
        active = self.sessions.latest_active(self.active_project_id)
        if active:
            # An ACTIVE session found at startup may be a crash-recovery candidate.
            self.session_id = active["id"]
            self.recovery_context = self.context.recover_latest(
                project_id=self.active_project_id, session_id=self.session_id
            ) or self.context.recover_latest(project_id=self.active_project_id)
            self.sessions.touch(self.session_id)
            self.events.append(
                "SESSION_RECOVERED", project_id=self.active_project_id,
                session_id=self.session_id, entity_type="session", entity_id=self.session_id,
                payload={"recovery_snapshot_found": bool(self.recovery_context)},
            )
        else:
            self.recovery_context = self.context.recover_latest(project_id=self.active_project_id)
            session = self.sessions.start(self.active_project_id, "ScholarRSI 工作会话")
            self.session_id = session["id"]
        self._session_opened = True
        return self.session_id

    def close_session(self) -> dict | None:
        if not self.session_id:
            return None
        snapshot = self.context.save_snapshot(
            self.active_project_id, self.session_id, "SESSION_RECOVERY"
        )
        self.sessions.close(self.session_id, snapshot_id=snapshot["id"])
        self.session_id = None
        self._session_opened = False
        return snapshot

    def rename_project(self, project_id: str, name: str, description: str | None = None) -> dict:
        project = self.projects.rename(project_id, name, description)
        self.events.append(
            "PROJECT_RENAMED", project_id=project_id, entity_type="project", entity_id=project_id,
            payload={"name": name},
        )
        return project

    def archive_project(self, project_id: str) -> None:
        self.projects.archive(project_id)
        if self.active_project_id == project_id:
            self.set_active_project(None)

    def search_memory(self, query: str, limit: int = 30) -> list[dict]:
        return self.memories.search(
            query, project_id=self.active_project_id,
            session_id=self.session_id, limit=limit,
        )

    def create_project(self, name: str, description: str = "", activate: bool = True) -> dict:
        project = self.projects.create(name, description)
        if activate:
            self.set_active_project(project["id"])
        return project

    def set_active_project(self, project_id: str | None) -> None:
        if project_id:
            project = self.projects.get(project_id)
            if not project or project.get("status") != "ACTIVE":
                raise KeyError(project_id)
        if project_id == self.active_project_id:
            return
        old_project = self.active_project_id
        if self.session_id:
            self.close_session()
        self.active_project_id = project_id
        self.settings.set("active_project_id", project_id)
        self.settings.set("active_project_explicit", bool(project_id))
        self.events.append(
            "ACTIVE_PROJECT_CHANGED", project_id=project_id,
            entity_type="project", entity_id=project_id or "",
            payload={"previous_project_id": old_project},
        )
        self.open_session()

    def add_memory(self, *, scope: str, title: str, content: str,
                   category: str = "NOTE", project_id: str | None = None,
                   session_id: str | None = None, **kwargs) -> dict:
        scope = scope.upper()
        if scope == "PROJECT" and project_id is None:
            project_id = self.active_project_id
        if scope == "GLOBAL":
            project_id = None
        if scope == "SESSION" and session_id is None:
            session_id = self.session_id or self.open_session()
        return self.memories.create(
            scope=scope, title=title, content=content, category=category,
            project_id=project_id, session_id=session_id, **kwargs,
        )

    def store_artifact(self, artifact_type: str, title: str, payload: dict,
                       *, project_id: str | None = None, status: str = "ACTIVE",
                       file_path: str = "", sha256: str = "", append_version: bool = False) -> dict:
        if project_id is None:
            project_id = self.active_project_id
        return self.artifacts.create(
            artifact_type=artifact_type, title=title, payload=payload,
            project_id=project_id, status=status, file_path=file_path,
            sha256=sha256, append_version=append_version,
        )

    def list_artifacts(self, artifact_type: str | None = None,
                       project_id: str | None = None, limit: int = 500) -> list[dict]:
        if project_id is None:
            project_id = self.active_project_id
        return self.artifacts.list(project_id=project_id, artifact_type=artifact_type, limit=limit)

    def update_artifact(self, artifact_id: str, *, payload: dict | None = None,
                        status: str | None = None) -> dict:
        return self.artifacts.update(artifact_id, payload=payload, status=status)

    def archive_artifact(self, artifact_id: str) -> None:
        self.artifacts.archive(artifact_id)

    def detect_potential_memory_conflicts(self, project_id: str | None = None) -> list[dict]:
        """Find exact-title/category collisions with different contents.

        This is a conservative candidate detector only. It never merges,
        deletes or rewrites memories; a human must review each candidate.
        """
        project_id = project_id if project_id is not None else self.active_project_id
        records = []
        if project_id:
            records.extend(self.memories.list(scope="PROJECT", project_id=project_id, limit=2000))
        records.extend(self.memories.list(scope="GLOBAL", limit=2000))
        if self.session_id:
            records.extend(self.memories.list(scope="SESSION", session_id=self.session_id, limit=1000))
        groups = {}
        for item in records:
            normalized = re.sub(r"\s+", " ", item["title"].strip().casefold())
            key = (item["category"].casefold(), normalized)
            groups.setdefault(key, []).append(item)
        candidates = []
        for grouped in groups.values():
            if len(grouped) < 2:
                continue
            for index, left in enumerate(grouped):
                for right in grouped[index + 1:]:
                    if left["content"].strip() == right["content"].strip():
                        continue
                    reason = "相同类别与标题下存在不同内容；仅为潜在冲突，需人工判断是否真正矛盾。"
                    candidate = self.memory_conflicts.add_candidate(left["id"], right["id"], reason)
                    candidates.append(candidate)
        return candidates

    def create_task_run(self, task_type: str, title: str, input_data: dict | None = None) -> dict:
        return self.task_runs.create(
            task_type, title, project_id=self.active_project_id,
            session_id=self.session_id, input_data=input_data or {},
        )

    def update_task_run(self, task_id: str, *, status: str, output: dict | None = None,
                        error_text: str | None = None, finished: bool = False) -> dict:
        return self.task_runs.update(
            task_id, status=status, output=output,
            error_text=error_text, finished=finished,
        )

    def create_snapshot(self, snapshot_type: str = "MANUAL") -> dict:
        return self.context.save_snapshot(
            self.active_project_id, self.session_id, snapshot_type
        )

    def create_backup(self, reason: str = "manual") -> dict:
        return self.backups.create_backup(reason)

    def health_report(self) -> dict:
        integrity = self.database.integrity_check()
        with self.database.read() as conn:
            counts = {}
            for table in (
                "projects", "sessions", "memory_items", "memory_conflicts",
                "artifacts", "events", "snapshots", "task_runs",
                "literature_sources", "literature_assets", "literature_parse_runs",
                "literature_sections", "literature_annotations",
                "knowledge_candidates", "knowledge_items", "code_repositories",
                "retrieval_index_runs", "literature_chunks", "retrieval_embeddings",
                "rag_synthesis_runs", "experiment_protocols", "experiment_runs",
                "experiment_run_events", "experiment_results", "experiment_failures",
                "mentor_annotations", "critic_reviews", "critic_findings", "revision_tasks",
                "manuscript_score_snapshots", "feedback_dataset_examples", "experience_records",
                "agent_execution_traces", "evolution_candidates", "evolution_evaluations",
                "system_release_versions",
                "manuscripts", "manuscript_sections",
                "manuscript_section_versions", "manuscript_versions",
                "manuscript_references", "manuscript_evidence_links",
            ):
                counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        return {
            "database_path": str(self.database.path),
            "journal_mode": self._journal_mode(),
            "integrity": integrity,
            "counts": counts,
            "active_project_id": self.active_project_id,
            "session_id": self.session_id,
        }

    def _journal_mode(self) -> str:
        with self.database.read() as conn:
            return conn.execute("PRAGMA journal_mode").fetchone()[0]

    def shutdown(self, backup: bool = False) -> None:
        self.close_session()
        if backup:
            self.create_backup("application_shutdown")
