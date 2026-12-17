"""Contracts at the catalog, workflow, checkpoint and host boundaries."""

import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import anyio
from mcp.shared.exceptions import MCPError
from starlette.testclient import TestClient

import _support
from noul import cli, errors, registry
from noul.core import catalog, execution
from noul.orchestrator import journal, local_tools, runner


def setUpModule():
    _support.isolate_environment()


def call_cli(*args, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(stdin)):
        code = cli.main(["skill", *args])
    return code, json.loads(out.getvalue() or err.getvalue())


class CatalogTests(unittest.TestCase):
    def test_every_capability_has_a_scientific_owner_except_settings(self):
        base = catalog.installed(registry.TOOLS)
        self.assertEqual(len(base.skills), 17)
        covered = {op.tool for s in base.skills for op in s.operations}
        self.assertEqual(set(registry.TOOLS) - covered, {"configure_noul"})
        self.assertEqual(base.digest, catalog.Catalog.build(reversed(base.skills), registry.TOOLS).digest)
        view = base.view(registry.TOOLS)
        self.assertEqual(view.listing("quero conferir números")["skills"][0]["id"], "claims")
        self.assertEqual(view.listing("no matching phrase")["skills"], [])
        ids = [s["id"] for s in view.plan("review")["steps"]]
        self.assertLess(ids.index("reading"), ids.index("claims"))
        self.assertEqual(ids[-1], "review")

    def test_operator_extension_is_data_and_invalid_snapshots_are_rejected(self):
        base = catalog.installed(registry.TOOLS).skills[0]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"NOUL_SKILL_DIR": tmp}):
            p = Path(tmp, "external.json")
            p.write_text(base.model_copy(update={"id": "external"}).model_dump_json(), encoding="utf-8")
            self.assertIn("external", catalog.installed(registry.TOOLS).view(registry.TOOLS).skills)
            p.write_text(base.model_dump_json(), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                catalog.installed(registry.TOOLS)
            with self.assertRaisesRegex(ValueError, "absolute directory"):
                catalog.Catalog.load(registry.TOOLS, Path("."))
        for change, issue in [({"requires": ("missing",)}, "dependency"), ({"requires": (base.id,)}, "cycle")]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, issue):
                catalog.Catalog.build([base.model_copy(update=change)], registry.TOOLS)
        with self.assertRaisesRegex(ValueError, "Unknown or duplicate tool"):
            catalog.Catalog.build([base], set())

    def test_large_catalog_is_paged_and_ties_have_a_stable_order(self):
        base = catalog.installed(registry.TOOLS).skills[0]
        entries = [
            base.model_copy(update={"id": f"item-{i:03d}", "requires": (), "intents": ("test-skill",)})
            for i in range(500)
        ]
        view = catalog.Catalog.build(reversed(entries), registry.TOOLS).view(registry.TOOLS)
        page = view.listing("test skill", 40)
        self.assertEqual((page["total"], page["next_offset"], len(page["skills"])), (500, 60, 20))
        self.assertEqual(page["skills"][0]["id"], "item-040")
        self.assertIsNone(view.listing("test skill", 480)["next_offset"])
        with self.assertRaises(ValueError):
            view.listing(limit=0)

    def test_http_and_mcp_project_exactly_the_same_public_catalog(self):
        from noul.server import http, mcp

        async def prompts():
            async with _support.mcp_client(mcp.build_server(profile="research", public=True)) as c:
                listing = await c.get_prompt("noul-skill", {"intent": "search"})
                plan = await c.get_prompt("noul-skill", {"id": "search"})
                with self.assertRaises(MCPError):
                    await c.get_prompt("noul-skill", {"id": "projects"})
                return [json.loads(x.messages[0].content.text) for x in (listing, plan)]

        listing, plan = anyio.run(prompts)
        with TestClient(http.build_app(public=True)) as c:
            self.assertEqual(c.get("/skills?intent=search").json(), listing)
            self.assertEqual(c.get("/skills/search").json(), plan)
            self.assertEqual(c.get("/skills/projects").status_code, 404)
            public_names = {t["name"] for t in c.get("/tools").json()["tools"]}
            for item in c.get("/skills").json()["skills"]:
                for step in c.get("/skills/" + item["id"]).json()["steps"]:
                    self.assertLessEqual({op["tool"] for op in step["operations"]}, public_names)
            self.assertIn("/skills/{id}", c.get("/openapi.json").json()["paths"])
        with TestClient(http.build_app(token="test-only")) as c:
            self.assertEqual(c.get("/skills").status_code, 401)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.view = catalog.installed(registry.TOOLS).view(registry.TOOLS)

    def test_cli_runs_single_tool_and_preserves_json_contract(self):
        code, listing = call_cli("list", "--intent", "escopo")
        self.assertEqual(code, 0)
        _, shown = call_cli("show", "scope")
        self.assertEqual(shown["catalog_digest"], listing["catalog_digest"])
        code, result = call_cli("run", "scope", "--args", "-", stdin='{"query":"creatine"}')
        self.assertEqual(code, 0)
        self.assertTrue(result["steps"]["main"]["output"]["needs_clarification"])
        self.assertFalse(result["saved"])
        self.assertEqual(call_cli("show", "unknown")[0], 1)

    def test_parallel_graph_resumes_only_unfinished_steps_and_enforces_workspace(self):
        barrier = threading.Barrier(2)
        seen = []

        def tool(name, args):
            seen.append((execution.run_id.get(), execution.step_id.get(), args["query"]))
            if args["query"] in ("first", "second"):
                barrier.wait(5)
            if args["query"] == "third":
                raise errors.HTTPError(503, "temporary source failure")
            return {"queries": [{"text": "third"}]}

        steps = [
            {"id": "a", "tool": "clarify_search_scope", "args": {"query": "first"}},
            {"id": "b", "tool": "clarify_search_scope", "args": {"query": "second"}},
            {
                "id": "c",
                "tool": "suggest_boolean_queries",
                "after": ["b"],
                "bindings": {"query": {"step": "a", "path": ["queries", 0, "text"]}},
            },
            {"id": "d", "tool": "clarify_search_scope", "args": {"query": "last"}, "after": ["c"]},
        ]
        with mock.patch.object(local_tools, "read", side_effect=tool):
            code, result = call_cli("run", "scope", "--workers", "2", "--save", "--steps", "-", stdin=json.dumps(steps))
        self.assertEqual((code, result["status"]), (1, "partial"))
        key = result["run_id"]
        self.assertEqual({(r, s) for r, s, _ in seen}, {(key, "a"), (key, "b"), (key, "c")})
        self.assertEqual(list(result["steps"]), ["a", "b", "c", "d"])
        self.assertEqual(result["steps"]["d"]["status"], "skipped")
        with mock.patch.object(local_tools, "read", return_value={"ok": True}) as reads:
            code, resumed = call_cli("resume", key)
            self.assertEqual((code, resumed["status"]), (0, "succeeded"))
            self.assertEqual(reads.call_count, 2)
            self.assertEqual(call_cli("resume", key)[0], 0)
            self.assertEqual(reads.call_count, 2)
        self.assertIn({"run_id": key, "skill": "scope", "total": 4, "completed": 4}, call_cli("runs")[1]["runs"])
        with tempfile.TemporaryDirectory() as other, mock.patch.dict(os.environ, {"NOUL_WORKSPACE": other}):
            self.assertNotIn(key, {r["run_id"] for r in journal.recent()})
            with self.assertRaisesRegex(ValueError, "Unknown"):
                journal.recover(key)
        with self.assertRaisesRegex(ValueError, "differs"):
            runner.execute(self.view, runner.Workflow(skill="scope", steps=steps[:1]), resume=key)

    def test_graph_preflight_rejects_invalid_plans_before_calls(self):
        a = {"id": "a", "tool": "search_papers", "args": {"query": "q"}}
        cases = [
            ([a, a], "Duplicate"),
            ([{**a, "after": ["b"]}], "Unknown dependency"),
            ([{**a, "after": ["a"]}], "cycle"),
            ([{**a, "tool": "zotero_push"}], "unavailable"),
            ([{**a, "args": {"query": "q", "project": "p"}}], "write operation"),
            ([{**a, "bindings": {"query": {"step": "a"}}}], "Ambiguous"),
            ([{**a, "bindings": {"missing": {"step": "a"}}}], "argument names"),
            ([{**a, "bindings": {"project": {"step": "a"}}}], "destination"),
        ]
        with mock.patch.object(local_tools, "read") as read:
            for steps, msg in cases:
                with self.subTest(issue=msg), self.assertRaisesRegex(ValueError, msg):
                    runner.execute(self.view, runner.Workflow(skill="search", steps=steps))
            read.assert_not_called()
        with self.assertRaisesRegex(ValueError, "workers"):
            runner.execute(self.view, runner.Workflow(skill="search", steps=[a]), workers=9)

    def test_bad_paths_and_unexpected_tool_failure_are_reported(self):
        a = {"id": "a", "tool": "clarify_search_scope", "args": {"query": "q"}}
        for path in (["absent"], [0], ["rows", -1]):
            b = {"id": "b", "tool": "suggest_boolean_queries", "bindings": {"query": {"step": "a", "path": path}}}
            with mock.patch.object(local_tools, "read", return_value={"rows": []}), self.subTest(path=path):
                result = runner.execute(self.view, runner.Workflow(skill="scope", steps=[a, b]))
                self.assertEqual(result["steps"]["b"]["status"], "failed")
        with mock.patch.object(local_tools, "read", side_effect=RuntimeError("private contents")):
            result = runner.execute(self.view, runner.Workflow(skill="scope", steps=[a]))
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["steps"]["a"]["error"], "RuntimeError")
