"""CLI adapter for skill discovery and execution."""

import json
import sys

from noul import registry
from noul.core import catalog
from noul.orchestrator import journal, runner
from noul.skills import bundles


def view():
    return catalog.installed(registry.TOOLS).view(registry.TOOLS)


def list_skills(args):
    return view().listing(args.intent, args.offset, args.limit)


def show(args):
    return view().plan(args.id)


def pack(args):
    from noul import install

    paths = bundles.pack(install._asset_root(), args.out, args.id, include_all=args.all)
    return {"archives": [str(path) for path in paths]}


def pretty_list(result, args):
    if not result["skills"]:
        return "No results on this page. Run `noul skill list --pretty` to browse all procedures."
    lines = [f"- `{s['id']}` — {s['title']}" for s in result["skills"]]
    if result["next_offset"] is not None:
        lines.append(f"Continue with `--offset {result['next_offset']}`.")
    lines.append("Use `noul skill show ID --pretty` to inspect a procedure.")
    return "\n".join(lines)


def pretty_show(result, args):
    selected = result["steps"][-1]
    lines = [
        f"# {selected['title']} ({selected['version']})",
        selected["goal"],
        selected["inputs"],
        bundles.procedure_markdown(result["steps"]),
    ]
    primary = selected["operations"][0]["tool"]
    lines.append(f"Inspect inputs with `noul tool {primary} --schema`.")
    if primary in registry.write_tools():
        lines.append(f"Use `noul tool {primary} --args -` for an authorized write.")
    else:
        lines.append(f"Run the first operation with `noul skill run {selected['id']} --args -` (JSON on stdin).")
    return "\n\n".join(lines)


def run(args):
    selected = view()
    if args.steps is not None:
        raw = sys.stdin.read() if args.steps == "-" else args.steps
        steps = json.loads(raw)
    else:
        plan = selected.plan(args.id)
        primary = plan["steps"][-1]["operations"][0]["tool"]
        raw = sys.stdin.read() if args.args == "-" else args.args
        steps = [{"id": "main", "tool": primary, "args": json.loads(raw or "{}")}]
    workflow = runner.Workflow(skill=args.id, steps=steps)
    return runner.execute(selected, workflow, save=args.save, workers=args.workers)


def runs(args):
    return {"runs": journal.recent()}


def resume(args):
    spec, _ = journal.recover(args.id)
    return runner.execute(
        view(), runner.Workflow.model_validate(spec["workflow"]), workers=args.workers, resume=args.id
    )


def setup(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--args", help="JSON arguments for the primary operation, or - for stdin")
    group.add_argument("--steps", help="JSON array of named tool calls and bindings, or - for stdin")
