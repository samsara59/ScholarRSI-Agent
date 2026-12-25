"""Tests for M2 dynamic Evolution Target Registry and dependency graph."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.storage import Database
from scholar_rsi.evolution.registry import EvolutionTargetRegistryService
from scholar_rsi.services.runtime import P2Runtime


class EvolutionTargetRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="scholarrsi_m2_registry_")
        self.root = Path(self.temp.name)
        self.database = Database(self.root / "core" / "scholar_rsi.sqlite3")
        self.service = EvolutionTargetRegistryService(self.database)

    def tearDown(self):
        self.temp.cleanup()

    def register(self, target_id, name=None):
        return self.service.register_target(
            target_id=target_id,
            target_type="AGENT",
            display_name=name or target_id,
            owner_module="tests.fixture",
            integration_status="DECLARED",
        )

    def test_bootstrap_registers_only_real_critic_target_and_is_idempotent(self):
        first = self.service.bootstrap_builtin_targets()
        second = self.service.bootstrap_builtin_targets()
        targets = self.service.list_targets()
        self.assertEqual(first["target_created"], 1)
        self.assertEqual(first["tracks_created"], 1)
        self.assertEqual(first["bindings_created"], 1)
        self.assertEqual(second["target_created"], 0)
        self.assertEqual(second["tracks_created"], 0)
        self.assertEqual(second["bindings_created"], 0)
        self.assertEqual([item["target_id"] for item in targets], ["scholar.critic"])
        critic = targets[0]
        self.assertEqual(critic["integration_status"], "CONNECTED")
        self.assertEqual({track["track_id"] for track in critic["tracks"]},
                         {"prompt"})
        self.assertEqual(critic["tracks"][0]["integration_status"], "CONNECTED")
        with self.database.read() as conn:
            event_count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_type='EVOLUTION_TARGET_REGISTERED'"
            ).fetchone()[0]
        self.assertEqual(event_count, 1)

    def test_arbitrary_target_type_and_track_are_extensible(self):
        target = self.register("research.custom_agent", "Custom Research Agent")
        track = self.service.register_track(
            target["target_id"], track_id="graph_search", track_type="CUSTOM_STRATEGY",
            display_name="Graph Search", integration_status="CONNECTED",
            allowed_strategies=["mcts", "beam_search"],
        )
        self.assertEqual(target["target_type"], "AGENT")
        self.assertEqual(track["track_type"], "CUSTOM_STRATEGY")
        self.assertEqual(track["allowed_strategies"], ["mcts", "beam_search"])

    def test_dependencies_topological_order_and_impact_closure(self):
        self.register("research.base")
        self.register("research.middle")
        self.register("research.downstream")
        self.service.set_dependencies("research.middle", [
            {"depends_on_target_id": "research.base", "dependency_type": "REQUIRES"}
        ])
        self.service.set_dependencies("research.downstream", [
            {"depends_on_target_id": "research.middle", "dependency_type": "REQUIRES"}
        ])
        graph = self.service.dependency_graph()
        self.assertEqual(graph["topological_order"], [
            "research.base", "research.middle", "research.downstream"
        ])
        self.assertEqual(
            self.service.impact_closure("research.base"),
            ["research.downstream", "research.middle"],
        )
        self.assertEqual(self.service.validate_registry()["valid"], True)

    def test_cycle_is_rejected_without_mutating_existing_graph(self):
        self.register("research.a")
        self.register("research.b")
        self.service.set_dependencies("research.a", [
            {"depends_on_target_id": "research.b"}
        ])
        with self.assertRaisesRegex(ValueError, "循环"):
            self.service.set_dependencies("research.b", [
                {"depends_on_target_id": "research.a"}
            ])
        edges = self.service.dependency_graph()["edges"]
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["target_id"], "research.a")

    def test_binding_keys_are_unique_and_retirement_is_audited(self):
        first = self.register("research.first")
        second = self.register("research.second")
        self.service.register_binding(first["target_id"], binding_type="WORKSPACE", binding_key="shared")
        with self.assertRaisesRegex(ValueError, "已被其他目标占用"):
            self.service.register_binding(second["target_id"], binding_type="WORKSPACE", binding_key="shared")
        retired = self.service.update_target(first["target_id"], lifecycle_status="RETIRED")
        self.assertEqual(retired["lifecycle_status"], "RETIRED")
        self.assertIsNotNone(retired["retired_at"])
        reactivated = self.service.update_target(first["target_id"], lifecycle_status="ACTIVE")
        self.assertIsNone(reactivated["retired_at"])

    def test_missing_dependency_and_invalid_ids_are_rejected(self):
        self.register("research.valid")
        with self.assertRaises(KeyError):
            self.service.set_dependencies("research.valid", [
                {"depends_on_target_id": "research.missing"}
            ])
        with self.assertRaises(ValueError):
            self.register("Research/Bad")
        with self.assertRaises(ValueError):
            self.service.register_target(
                target_id="research.bad", target_type="AGENT", display_name="Bad",
                integration_status="FAKE_STATUS",
            )

    def test_legacy_binding_resolves_without_rewriting_old_candidate_rows(self):
        self.service.bootstrap_builtin_targets()
        self.service.register_binding("scholar.critic", binding_type="LEGACY_TARGET_KEY", binding_key="critic.system_prompt")
        resolved = self.service.resolve_binding("LEGACY_TARGET_KEY", "critic.system_prompt")
        self.assertEqual(resolved["target_id"], "scholar.critic")
        with self.database.read() as conn:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        self.assertIn("evolution_candidates", tables)
        self.assertIn("evolution_target_bindings", tables)

    def test_v10_database_migrates_through_v11_to_v12(self):
        path = self.root / "core" / "scholar_rsi.sqlite3"
        with self.database.transaction() as conn:
            conn.execute(
                """INSERT INTO evolution_candidates(
                    id,project_id,candidate_type,target_key,baseline_version,candidate_version,
                    change_json,rationale,status,created_at,updated_at
                ) VALUES('legacy-candidate',NULL,'PROMPT','critic.system_prompt','v1','v2',
                         '{"add":"probe"}','preserve during M2','DRAFT','2026-12-01','2026-12-01')"""
            )
            conn.execute("DROP TABLE evolution_target_bindings")
            conn.execute("DROP TABLE evolution_target_dependencies")
            conn.execute("DROP TABLE evolution_target_tracks")
            conn.execute("DROP TABLE evolution_targets")
            conn.execute("DELETE FROM schema_migrations WHERE version=11")
            conn.execute("PRAGMA user_version=10")
        upgraded = Database(path)
        with upgraded.read() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 12)
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        self.assertTrue({
            "evolution_targets", "evolution_target_tracks",
            "evolution_target_dependencies", "evolution_target_bindings",
        }.issubset(tables))
        self.assertTrue(upgraded.integrity_check()["ok"])
        with upgraded.read() as conn:
            preserved = conn.execute(
                "SELECT target_key FROM evolution_candidates WHERE id='legacy-candidate'"
            ).fetchone()
        self.assertEqual(preserved[0], "critic.system_prompt")

    def test_runtime_bootstraps_critic_target_after_database_backup(self):
        db_path = self.root / "runtime" / "scholar_rsi.sqlite3"
        runtime = P2Runtime(db_path, self.root / "runtime" / "backups")
        try:
            target = runtime.evolution_targets.get_target("scholar.critic")
            self.assertEqual(target["display_name"], "论文审阅与经验")
            self.assertEqual(target["integration_status"], "CONNECTED")
        finally:
            runtime.shutdown()

    def test_binding_status_reactivation_returns_persisted_state_and_is_audited(self):
        target = self.register("research.binding_owner")
        created = self.service.register_binding(
            target["target_id"], binding_type="SERVICE", binding_key="probe.service",
            binding_status="DISABLED", config={"role": "probe"},
        )
        self.assertEqual(created["binding_status"], "DISABLED")

        activated = self.service.register_binding(
            target["target_id"], binding_type="SERVICE", binding_key="probe.service",
            binding_status="ACTIVE", config={"role": "probe"},
        )
        self.assertEqual(activated["binding_status"], "ACTIVE")
        persisted = self.service.get_target_binding(
            target["target_id"], "SERVICE", "probe.service"
        )
        self.assertEqual(persisted["binding_status"], "ACTIVE")
        self.assertEqual(self.service.resolve_binding("SERVICE", "probe.service")["target_id"],
                         target["target_id"])

        disabled = self.service.set_binding_status(
            target["target_id"], "SERVICE", "probe.service", "DISABLED"
        )
        self.assertEqual(disabled["binding_status"], "DISABLED")
        with self.database.read() as conn:
            events = conn.execute(
                """SELECT COUNT(*) FROM events
                   WHERE event_type='EVOLUTION_TARGET_BINDING_STATUS_CHANGED'
                     AND entity_id=?""",
                (target["target_id"],),
            ).fetchone()[0]
        self.assertEqual(events, 2)

    def test_bootstrap_does_not_reactivate_operator_disabled_binding_or_retired_target(self):
        self.service.bootstrap_builtin_targets()
        self.service.set_binding_status(
            "scholar.critic", "SERVICE", "system_rsi", "DISABLED"
        )
        second = self.service.bootstrap_builtin_targets()
        self.assertEqual(second["bindings_created"], 0)
        self.assertEqual(
            self.service.get_target_binding(
                "scholar.critic", "SERVICE", "system_rsi"
            )["binding_status"],
            "DISABLED",
        )

        self.service.update_target("scholar.critic", lifecycle_status="RETIRED")
        third = self.service.bootstrap_builtin_targets()
        self.assertEqual(third["target"]["lifecycle_status"], "RETIRED")
        self.assertEqual(third["tracks_created"], 0)
        self.assertEqual(third["bindings_created"], 0)

    def test_retired_target_rejects_track_binding_and_dependency_mutations(self):
        retired = self.register("research.retired")
        active = self.register("research.active")
        self.service.update_target(retired["target_id"], lifecycle_status="RETIRED")

        with self.assertRaisesRegex(ValueError, "已退役目标"):
            self.service.register_track(
                retired["target_id"], track_id="new_track", track_type="PROMPT",
                display_name="New Track",
            )
        with self.assertRaisesRegex(ValueError, "已退役目标"):
            self.service.register_binding(
                retired["target_id"], binding_type="SERVICE", binding_key="retired.service"
            )
        with self.assertRaisesRegex(ValueError, "已退役目标"):
            self.service.set_dependencies(retired["target_id"], [])
        with self.assertRaisesRegex(ValueError, "已退役目标"):
            self.service.set_dependencies(active["target_id"], [
                {"depends_on_target_id": retired["target_id"]}
            ])

    def test_paused_target_allows_disabled_draft_binding_but_blocks_activation(self):
        target = self.register("research.paused")
        self.service.update_target(target["target_id"], lifecycle_status="PAUSED")
        draft = self.service.register_binding(
            target["target_id"], binding_type="EVALUATOR", binding_key="draft.eval",
            binding_status="DISABLED", config={"purpose": "draft"},
        )
        self.assertEqual(draft["binding_status"], "DISABLED")
        with self.assertRaisesRegex(ValueError, "暂停目标"):
            self.service.register_binding(
                target["target_id"], binding_type="SERVICE", binding_key="active.service",
                binding_status="ACTIVE",
            )
        with self.assertRaisesRegex(ValueError, "PAUSED 目标"):
            self.service.set_binding_status(
                target["target_id"], "EVALUATOR", "draft.eval", "ACTIVE"
            )

    def test_duplicate_target_track_and_binding_definitions_conflict_explicitly(self):
        first = self.register("research.immutable", "First Name")
        repeated = self.register("research.immutable", "First Name")
        self.assertEqual(first["target_id"], repeated["target_id"])
        with self.assertRaisesRegex(ValueError, "目标定义冲突"):
            self.register("research.immutable", "Different Name")

        track = self.service.register_track(
            "research.immutable", track_id="prompt", track_type="PROMPT",
            display_name="Prompt Track", metadata={"version": 1},
        )
        self.assertEqual(track["display_name"], "Prompt Track")
        self.service.register_track(
            "research.immutable", track_id="prompt", track_type="PROMPT",
            display_name="Prompt Track", metadata={"version": 1},
        )
        with self.assertRaisesRegex(ValueError, "轨道定义冲突"):
            self.service.register_track(
                "research.immutable", track_id="prompt", track_type="PROMPT",
                display_name="Renamed Prompt Track", metadata={"version": 1},
            )

        self.service.register_binding(
            "research.immutable", binding_type="SERVICE", binding_key="stable.service",
            config={"adapter": "v1"},
        )
        with self.assertRaisesRegex(ValueError, "绑定定义冲突"):
            self.service.register_binding(
                "research.immutable", binding_type="SERVICE", binding_key="stable.service",
                config={"adapter": "v2"},
            )

    def test_impact_closure_separates_active_and_retired_dependents(self):
        self.register("research.base")
        self.register("research.active_child")
        self.register("research.paused_child")
        self.register("research.retired_child")
        self.service.set_dependencies("research.active_child", [
            {"depends_on_target_id": "research.base"}
        ])
        self.service.set_dependencies("research.paused_child", [
            {"depends_on_target_id": "research.base"}
        ])
        self.service.update_target("research.paused_child", lifecycle_status="PAUSED")
        self.service.set_dependencies("research.retired_child", [
            {"depends_on_target_id": "research.base"}
        ])
        self.service.update_target("research.retired_child", lifecycle_status="RETIRED")

        self.assertEqual(
            self.service.impact_closure("research.base"),
            ["research.active_child", "research.paused_child"],
        )
        details = self.service.impact_closure_details("research.base")
        self.assertEqual(details["active_dependents"], ["research.active_child"])
        self.assertEqual(details["paused_dependents"], ["research.paused_child"])
        self.assertEqual(details["historical_dependents"], ["research.retired_child"])
        graph = self.service.dependency_graph()
        self.assertNotIn("research.retired_child", [x["target_id"] for x in graph["nodes"]])
        self.assertEqual(len(graph["edges"]), 2)

    def test_retiring_target_ignores_already_retired_dependents(self):
        self.register("research.base")
        self.register("research.old_child")
        self.service.set_dependencies("research.old_child", [
            {"depends_on_target_id": "research.base"}
        ])
        self.service.update_target("research.old_child", lifecycle_status="RETIRED")
        retired = self.service.update_target("research.base", lifecycle_status="RETIRED")
        self.assertEqual(retired["lifecycle_status"], "RETIRED")

    def test_reactivation_cannot_steal_active_binding_from_another_target(self):
        first = self.register("research.binding_first")
        second = self.register("research.binding_second")
        self.service.register_binding(
            first["target_id"], binding_type="SERVICE", binding_key="shared.runtime",
            binding_status="ACTIVE", config={"owner": "first"},
        )
        self.service.register_binding(
            second["target_id"], binding_type="SERVICE", binding_key="shared.runtime",
            binding_status="DISABLED", config={"owner": "second"},
        )
        with self.assertRaisesRegex(ValueError, "活动绑定已被其他目标占用"):
            self.service.set_binding_status(
                second["target_id"], "SERVICE", "shared.runtime", "ACTIVE"
            )
        self.assertEqual(
            self.service.get_target_binding(
                second["target_id"], "SERVICE", "shared.runtime"
            )["binding_status"],
            "DISABLED",
        )
        self.assertEqual(
            self.service.resolve_binding("SERVICE", "shared.runtime")["target_id"],
            first["target_id"],
        )

    def test_retirement_is_blocked_by_active_or_paused_dependents(self):
        self.register("research.retirement_base")
        self.register("research.retirement_child")
        self.service.set_dependencies("research.retirement_child", [
            {"depends_on_target_id": "research.retirement_base"}
        ])
        with self.assertRaisesRegex(ValueError, "仍被其他目标依赖"):
            self.service.update_target("research.retirement_base", lifecycle_status="RETIRED")
        self.service.update_target("research.retirement_child", lifecycle_status="PAUSED")
        with self.assertRaisesRegex(ValueError, "仍被其他目标依赖"):
            self.service.update_target("research.retirement_base", lifecycle_status="RETIRED")


if __name__ == "__main__":
    unittest.main()
