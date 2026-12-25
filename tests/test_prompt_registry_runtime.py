import tempfile
import unittest
from pathlib import Path

from scholar_rsi.services.runtime import P2Runtime


class PromptRegistryRuntimeIntegrationTests(unittest.TestCase):
    def test_runtime_seeds_registry_without_changing_schema_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = P2Runtime(root / "core" / "app.sqlite3", root / "backups")
            try:
                summary = runtime.prompt_registry.summary()
                self.assertIn("pdf.rule_extraction", summary)
                self.assertIn("critic.system_prompt", summary)
                self.assertIn("writing.system_prompt", summary)
                self.assertIs(runtime.literature.prompt_registry, runtime.prompt_registry)
                self.assertIs(runtime.critic.prompt_registry, runtime.prompt_registry)
                self.assertIs(runtime.manuscripts.prompt_registry, runtime.prompt_registry)
                self.assertFalse(hasattr(runtime, "academic_evaluation"))
                with runtime.database.read() as conn:
                    version = conn.execute("PRAGMA user_version").fetchone()[0]
                    tables = {
                        row[0] for row in conn.execute(
                            "SELECT name FROM sqlite_master WHERE type='table'"
                        )
                    }
                self.assertEqual(version, 12)
                self.assertIn("prompt_registry_versions", tables)
                self.assertIn("prompt_registry_active", tables)
            finally:
                runtime.shutdown()


if __name__ == "__main__":
    unittest.main()
