"""Portable Agent Skills, installer upgrades and CLI fallback."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
from zipfile import ZipFile

import _support
from noul import cli, install, registry
from noul.core import catalog


def setUpModule():
    _support.isolate_environment()


def invoke(*args):
    output = io.StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        code = cli.main(list(args))
    return code, output.getvalue()


class DistributionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        patch = mock.patch.object(install, "HOME", self.home)
        patch.start()
        self.addCleanup(patch.stop)

    def test_portable_install_matches_zip_without_modifying_client_settings(self):
        targets = ["codex", "claude", "--skill-only"]
        self.assertEqual(invoke("install", *targets, "--check")[0], 1)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(invoke("install", *targets)[0], 0)
        self.assertEqual(invoke("install", *targets, "--check")[0], 0)
        for filename in (".claude.json", ".codex/config.toml", ".codex/AGENTS.md", ".claude/agents"):
            self.assertFalse((self.home / filename).exists())
        code, out = invoke("skill", "pack", "--out", str(self.home))
        self.assertEqual(code, 0)
        with ZipFile(json.loads(out)["archives"][0]) as archive:
            self.assertEqual(len(archive.namelist()), 5)
            for name in archive.namelist():
                self.assertTrue(name.startswith("noul-search/"))
                self.assertTrue(name.endswith(".md"))
                self.assertNotIn("evals", name)
                for root in (".agents/skills", ".claude/skills"):
                    self.assertEqual(archive.read(name), (self.home / root / name).read_bytes())
        extra = self.home / ".agents/skills/noul-search/notes.md"
        extra.write_text("my notes", encoding="utf-8")
        self.assertEqual(invoke("install", *targets, "--uninstall")[0], 0)
        self.assertTrue(extra.exists())
        self.assertFalse(extra.with_name("SKILL.md").exists())
        self.assertFalse((self.home / ".claude/skills/noul-search").exists())
        with self.assertRaises(SystemExit):
            invoke("install", "claude-desktop", "--skill-only")

    @unittest.skipIf(os.name == "nt", "requires symlinks")
    def test_uninstall_leaves_a_linked_skill_intact(self):
        root = self.home / ".agents/skills"
        root.mkdir(parents=True)
        source = self.home / "shared"
        source.mkdir()
        (source / "SKILL.md").write_text("shared", encoding="utf-8")
        (root / "noul-search").symlink_to(source)
        self.assertEqual(invoke("install", "codex", "--skill-only", "--uninstall")[0], 1)
        self.assertEqual((source / "SKILL.md").read_text(encoding="utf-8"), "shared")

    def test_legacy_codex_upgrade_fixes_stale_command_once(self):
        legacy = self.home / ".codex/skills/noul-search/SKILL.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("python noul_cli.py", encoding="utf-8")
        instructions = self.home / ".codex/AGENTS.md"
        instructions.write_text("User preference\n" + "\n".join([install.MARK[0], "noul_cli.py", install.MARK[1]]))
        self.assertEqual(invoke("install", "codex", "--check")[0], 1)
        self.assertIn("noul_cli.py", instructions.read_text())
        self.assertEqual(invoke("install", "codex")[0], 0)
        self.assertEqual(invoke("install", "codex", "--check")[0], 0)
        self.assertFalse((self.home / ".agents").exists())
        for path in (instructions, legacy):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("noul_cli.py", text)
            self.assertIn(install.cli_command(install._default_runner()), text)
        self.assertIn("User preference", instructions.read_text(encoding="utf-8"))
        self.assertEqual(instructions.read_text(encoding="utf-8").count(install.MARK[0]), 1)

    def test_archives_are_stable_self_contained_and_exclude_local_manifests(self):
        view = catalog.Catalog.load(registry.TOOLS).view(registry.TOOLS)
        local = view.skills["scope"].model_copy(update={"id": "private", "title": "LOCAL ONLY"})
        (self.home / "private.json").write_text(local.model_dump_json(), encoding="utf-8")
        args = ["skill", "pack", "--out", str(self.home)]
        with mock.patch.dict(os.environ, {"NOUL_SKILL_DIR": str(self.home)}):
            code, out = invoke(*args, "--all")
            self.assertEqual(code, 0)
            self.assertEqual(invoke(*args, "private")[0], 1)
            self.assertEqual(invoke(*args, "scope", "--all")[0], 1)
            self.assertEqual(invoke(*args, "../escape")[0], 1)
        paths = [Path(path) for path in json.loads(out)["archives"]]
        self.assertEqual(len(set(paths)), len(view.skills) + 1)
        for path in paths:
            with self.subTest(skill=path.stem), ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
                body = archive.read(f"{path.stem}/SKILL.md").decode()
                self.assertIn(f"name: {path.stem}\n", body)
                for marker in (
                    "LOCAL ONLY",
                    "${CLAUDE_PLUGIN_ROOT}",
                    "__NOUL_DIR__",
                    str(self.home),
                    str(_support.ROOT),
                ):
                    self.assertNotIn(marker, body)
                if path.stem != "noul-search":
                    key = "search" if path.stem == "noul-literature-search" else path.stem.removeprefix("noul-")
                    for step in view.plan(key)["steps"]:
                        for op in step["operations"]:
                            self.assertIn(op["instruction"], body)
        before = (self.home / "noul-review.zip").read_bytes()
        self.assertEqual(invoke(*args, "review")[0], 0)
        self.assertEqual(before, (self.home / "noul-review.zip").read_bytes())

    def test_discover_and_inspect_tools_without_executing_them(self):
        with mock.patch.object(registry, "call") as call:
            self.assertIn("synthesis", invoke("skill", "list", "--intent", "revisão de literatura", "--pretty")[1])
            self.assertIn("claims", invoke("skill", "list", "--intent", "conferir números", "--pretty")[1])
            self.assertIn("--offset 1", invoke("skill", "list", "--limit", "1", "--pretty")[1])
            self.assertIn("No results", invoke("skill", "list", "--intent", "unmatched", "--pretty")[1])
            self.assertIn("noul tool verify_paper_claims --schema", invoke("skill", "show", "claims", "--pretty")[1])
            self.assertIn("noul tool export_obsidian_notes --args", invoke("skill", "show", "library", "--pretty")[1])
            code, output = invoke("tool", "verify_paper_claims", "--schema")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output), registry.input_schema("verify_paper_claims"))
            self.assertEqual(invoke("tool", "unknown", "--schema")[0], 1)
            call.assert_not_called()
