"""The release workflow: jobs downstream of optional (skippable) jobs must not inherit the implicit success().
Every workflow pins its actions by commit SHA, and the container installs from the lockfile."""

import json
import re
import unittest

import _support

WORKFLOW = _support.ROOT / ".github/workflows/release.yml"
STATUS_FUNCTIONS = ("always()", "!cancelled()", "success()", "failure()", "cancelled()")


def _jobs(text):
    """{job: (needs, if)} from the workflow, parsed with regexes (no YAML dependency in the test suite)."""
    jobs = {}
    for match in re.finditer(r"^  ([a-z][a-z0-9-]*):\n((?:    .*\n|\n)+)", text, re.M):
        body = match.group(2)
        needs = re.search(r"^    needs: *(.+)$", body, re.M)
        cond = re.search(r"^    if: *(.+)$", body, re.M)
        jobs[match.group(1)] = (
            re.findall(r"[a-z][a-z0-9-]*", needs.group(1)) if needs else [],
            cond.group(1) if cond else "",
        )
    return jobs


class ReleaseWorkflowTests(unittest.TestCase):
    def test_jobs_after_skippable_jobs_use_a_status_function(self):
        jobs = _jobs(WORKFLOW.read_text(encoding="utf-8"))
        self.assertIn("publish", jobs)
        skippable = {name for name, (_, cond) in jobs.items() if "vars." in cond}  # e.g. signing only with secrets

        def downstream_of_skippable(name, seen=()):
            needs = jobs.get(name, ([], ""))[0]
            return any(n in skippable or (n not in seen and downstream_of_skippable(n, (*seen, n))) for n in needs)

        for name, (_, cond) in jobs.items():
            if cond and downstream_of_skippable(name):
                with self.subTest(job=name):
                    self.assertTrue(any(f in cond for f in STATUS_FUNCTIONS), f"{name}: {cond}")


if __name__ == "__main__":
    unittest.main()


class SupplyChainTests(unittest.TestCase):
    def test_mcpb_lock_excludes_vulnerable_transitive_versions(self):
        lock = _support.ROOT / "packaging/mcpb/package-lock.json"
        packages = json.loads(lock.read_text(encoding="utf-8"))["packages"]
        # Check nested copies too, even if the top-level version is patched.
        minimum = {"node-forge": (1, 4, 4), "zod": (4, 6, 6)}
        for path, package in packages.items():
            name = path.rsplit("/", 1)[-1]
            if name in minimum:
                with self.subTest(path=path):
                    self.assertRegex(package["version"], r"^\d+\.\d+\.\d+$")
                    self.assertGreaterEqual(tuple(map(int, package["version"].split("."))), minimum[name])

    def test_every_action_is_pinned_to_a_commit(self):
        workflows = sorted((_support.ROOT / ".github/workflows").glob("*.yml"))
        self.assertTrue(workflows)
        for path in workflows:
            for line in path.read_text(encoding="utf-8").splitlines():
                ref = re.search(r"^\s*(?:-\s*)?uses:\s*(\S+)", line)
                if not ref or ref.group(1).startswith("./"):
                    continue
                with self.subTest(workflow=path.name, action=ref.group(1)):
                    self.assertRegex(ref.group(1), r"@[0-9a-f]{40}$", "pin the action by SHA (# vX.Y.Z comment)")
                    self.assertRegex(line, r"# v\d", "name the pinned release in a trailing comment")

    def test_dependabot_keeps_the_pins_current(self):
        config = (_support.ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
        for ecosystem in ("github-actions", "docker", "uv", "npm"):
            with self.subTest(ecosystem=ecosystem):
                self.assertRegex(config, rf"package-ecosystem: {ecosystem}\n\s+director(?:y|ies): ")

    def test_the_container_installs_the_locked_dependencies(self):
        dockerfile = (_support.ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("uv.lock", dockerfile)
        self.assertIn("export --frozen --no-dev", dockerfile)
        self.assertIn("--require-hashes", dockerfile)
        self.assertIn("--require-hashes -r /tmp/build-backend.txt", dockerfile)  # the build backend is pinned too
        self.assertIn("pip install --no-cache-dir --no-deps --no-build-isolation .", dockerfile)
        self.assertRegex(dockerfile, r"astral-sh/uv:[\d.]+@sha256:[0-9a-f]{64}")

    def test_workflows_keep_least_privilege(self):
        workflows = _support.ROOT / ".github/workflows"
        for path in sorted(workflows.glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            top = text.split("\njobs:", 1)[0]
            with self.subTest(workflow=path.name):
                self.assertNotIn("id-token: write", top, "grant id-token only to the job that needs it")
                self.assertNotIn("pages: write", top)
                for checkout in re.finditer(r"uses: actions/checkout@\S+.*\n((?:\s{8,}.*\n){0,4})", text):
                    self.assertIn("persist-credentials: false", checkout.group(1), "checkout keeps no token")
