"""Directory packages must stay in sync with the deployed profile and the site."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from scripts import build_plugins as plugins

import _support
from noul import __version__
from noul.server import common


def setUpModule():
    _support.isolate_environment()


class DirectoryPluginTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((plugins.SITE / "config.json").read_text(encoding="utf-8"))
        self.tools = {t["name"]: t for t in common.visible_tools("research", allow_write=False, public=True)}
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = plugins.build(Path(temp.name), check=True)

    def test_remote_packages_share_the_exact_endpoint_and_read_only_skill(self):
        endpoint = self.cfg["connector_url"]
        claude = json.loads(plugins.CLAUDE.read_text(encoding="utf-8"))
        self.assertEqual(claude["mcpServers"], {"noul": {"type": "http", "url": endpoint}})
        market = json.loads((_support.ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        entries = {p["name"]: p["source"] for p in market["plugins"]}
        self.assertEqual(_support.ROOT / entries[claude["name"]], plugins.PLUGIN)
        self.assertEqual(entries["noul-search-agent"], ".")
        skill = (plugins.PLUGIN / plugins.SKILL).read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"`([a-z_]+)`", skill)), set(self.tools))
        for tool in self.tools.values():
            annotations = tool["annotations"]
            self.assertTrue(annotations["title"])
            self.assertTrue(annotations["readOnlyHint"])
            self.assertFalse(annotations["destructiveHint"])
            self.assertIsInstance(annotations["openWorldHint"], bool)
        with (
            ZipFile(self.out / "noul-search-plugin.zip") as portable,
            ZipFile(self.out / "noul-search-openai.zip") as codex,
        ):
            self.assertEqual(set(portable.namelist()), {"plugin.json", "mcp.json", plugins.SKILL})
            self.assertEqual(
                set(codex.namelist()), {".codex-plugin/plugin.json", ".mcp.json", plugins.SKILL, "assets/noul.svg"}
            )
            for bundle in (portable, codex):
                self.assertEqual(bundle.read(plugins.SKILL).decode(), skill)
            for manifest in (
                claude,
                json.loads(portable.read("plugin.json")),
                json.loads(codex.read(".codex-plugin/plugin.json")),
            ):
                self.assertEqual(manifest["version"], __version__)
                self.assertEqual(manifest["name"], "noul-search")
            self.assertEqual(
                json.loads(portable.read("mcp.json"))["mcpServers"],
                {"noul": {"type": "streamable-http", "url": endpoint}},
            )
            self.assertEqual(
                json.loads(codex.read(".mcp.json"))["mcpServers"],
                {"noul": {"url": endpoint, "extensions": {"com.openai": {"auth": {"type": "none"}}}}},
            )

    def test_openai_review_cases_and_listing(self):
        with ZipFile(self.out / "noul-search-openai.zip") as bundle:
            manifest = json.loads(bundle.read(".codex-plugin/plugin.json"))
            listing = manifest["interface"]
            for key in ("logo", "composerIcon"):
                self.assertTrue(bundle.read(listing[key].removeprefix("./")))
        self.assertEqual(listing["websiteURL"], self.cfg["website"])
        for key in ("privacyPolicyURL", "termsOfServiceURL", "supportURL"):
            self.assertTrue(listing[key].startswith(listing["websiteURL"]))
            filename = listing[key].removeprefix(listing["websiteURL"])
            self.assertTrue((plugins.SITE / filename).is_file())
        cases = manifest["extensions"]["com.openai"]["review"]["test_cases"]
        self.assertEqual((len(cases["positive"]), len(cases["negative"])), (5, 3))
        for case in cases["positive"] + cases["negative"]:
            self.assertTrue(all(case[k] for k in ("description", "prompt", "expected_behavior")))
        for case in cases["positive"]:
            for tool in case["tools_triggered"].split(","):
                self.assertIn(tool.strip(), self.tools)

    def test_reproducible_archives_and_clean_endpoint(self):
        original = {p.name: p.read_bytes() for p in self.out.glob("*.zip")}
        plugins.build(self.out, check=True)
        self.assertEqual(original, {p.name: p.read_bytes() for p in self.out.glob("*.zip")})
        for url in (
            "",
            "http://host/mcp",
            "https://user:pass@host/mcp",
            "https://host/mcp?key=x",
            "https://host/#token",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                plugins.manifests({**self.cfg, "connector_url": url})
