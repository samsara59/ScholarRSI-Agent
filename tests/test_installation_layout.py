"""Verify database selection without opening the user's library."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scholar_rsi.adapters.codex import SkillLibrary
from scholar_rsi.services.runtime import P2Runtime


class InstallationLayoutTests(TestCase):
    def test_split_data_keeps_skills_in_code_directory(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            relative_db = Path("data/core/scholar_rsi.sqlite3")
            split = root / "ScholarRSI-Data" / relative_db
            split.parent.mkdir(parents=True)
            split.touch()
            skill = root / "skills" / "example" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("---\nname: example\ndescription: Example\n---\nBody", encoding="utf8")
            with patch.object(P2Runtime, "__init__", return_value=None) as init:
                runtime = P2Runtime.from_project_root(root)
                init.assert_called_once_with(split, split.parent / "backups")
                self.assertEqual(runtime.code_root, root)
                skills = SkillLibrary(runtime.code_root / "skills").scan()
                self.assertEqual(list(skills), ["example"])

    def test_prefer_existing_standard_library_when_both_exist(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for location in (root / "ScholarRSI-Data", root):
                database = location / "data/core/scholar_rsi.sqlite3"
                database.parent.mkdir(parents=True)
                database.touch()
            with patch.object(P2Runtime, "__init__", return_value=None) as init:
                P2Runtime.from_project_root(root)
                init.assert_called_once_with(database, database.parent / "backups")
