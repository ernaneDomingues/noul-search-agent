"""Run an explicit, bounded graph of scientific reads locally. Human judgments stay with the host."""

from __future__ import annotations

import time
import uuid
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from graphlib import TopologicalSorter
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from noul import __version__, errors, log
from noul.core import execution
from noul.core.catalog import SkillView
from noul.core.ports import Checkpoints, ToolRuntime
from noul.orchestrator import journal, local_tools


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: str
    path: list[str | int] = Field(default_factory=list, max_length=12)


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    after: list[str] = Field(default_factory=list)
    bindings: dict[str, Binding] = Field(default_factory=dict)

    def dependencies(self) -> set[str]:
        return {*self.after, *(ref.step for ref in self.bindings.values())}


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill: str
    steps: list[Step] = Field(min_length=1, max_length=64)


def _validate(workflow: Workflow, view: SkillView, tools: ToolRuntime) -> None:
    plan = view.plan(workflow.skill)
    allowed = {op["tool"] for skill in plan["steps"] for op in skill["operations"]}
    ids = {step.id for step in workflow.steps}
    if len(ids) != len(workflow.steps):
        raise ValueError("Duplicate workflow step")
    for step in workflow.steps:
        if step.tool not in allowed:
            raise ValueError(f"Tool {step.tool} is unavailable for skill {workflow.skill}")
        if step.dependencies() - ids:
            raise ValueError(f"Unknown dependency for step {step.id}")
        tools.validate(step.tool, step.args, set(step.bindings))
    tuple(TopologicalSorter({s.id: s.dependencies() for s in workflow.steps}).static_order())


def _run_step(run_id: str, step: Step, parents: dict, tools: ToolRuntime, store: Checkpoints | None) -> dict:
    run_token = execution.run_id.set(run_id)
    step_token = execution.step_id.set(step.id)
    started = time.monotonic()
    try:
        args = dict(step.args)
        for field, ref in step.bindings.items():
            value = parents[ref.step]["output"]
            for key in ref.path:
                object_key = isinstance(value, dict) and isinstance(key, str)
                array_index = isinstance(value, list) and isinstance(key, int) and key >= 0
                if not (object_key or array_index):
                    raise ValueError("Invalid binding path")
                value = value[key]
            args[field] = value
        output = tools.read(step.tool, args)
        result: dict[str, Any] = {"status": "succeeded", "output": output}
        warnings = getattr(output, "warnings", None)
        if warnings:
            result["warnings"] = list(warnings)
        return store.complete(run_id, step.id, result) if store is not None else result
    except (errors.HTTPError, ValueError, KeyError, IndexError) as exc:
        return {"status": "failed", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - isolate a failed provider or checkpoint from independent reads
        return {"status": "failed", "error": type(exc).__name__}
    finally:
        log.logger.info(
            "workflow step run_id=%s step=%s tool=%s duration_ms=%.0f",
            run_id,
            step.id,
            step.tool,
            (time.monotonic() - started) * 1000,
        )
        execution.step_id.reset(step_token)
        execution.run_id.reset(run_token)


def execute(
    view: SkillView,
    workflow: Workflow,
    *,
    save: bool = False,
    workers: int = 1,
    resume: str | None = None,
    tools: ToolRuntime = local_tools,
    store: Checkpoints = journal,
) -> dict:
    if not 1 <= workers <= 8:
        raise ValueError("workers must be between 1 and 8")
    _validate(workflow, view, tools)
    spec = {"runtime": __version__, "catalog_digest": view.digest, "workflow": workflow.model_dump(mode="json")}
    run_id = resume or uuid.uuid4().hex
    log.logger.info("workflow started run_id=%s skill=%s digest=%s", run_id, workflow.skill, view.digest)
    results: dict[str, dict] = {}
    if resume:
        previous, results = store.recover(resume)
        if previous != spec:
            raise ValueError("The saved runtime, catalog or workflow differs from this one")
    elif save:
        store.start(run_id, spec)
    pending = {s.id: s for s in workflow.steps if s.id not in results}
    running: dict[Future, str] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while pending or running:
            for key, step in list(pending.items()):
                if len(running) >= workers:
                    break
                deps = step.dependencies()
                if not deps <= results.keys():
                    continue
                del pending[key]
                parents = {dep: results[dep] for dep in deps}
                if any(r["status"] != "succeeded" for r in parents.values()):
                    results[key] = {"status": "skipped", "reason": "dependency failed"}
                    continue
                future = pool.submit(_run_step, run_id, step, parents, tools, store if save or resume else None)
                running[future] = key
            if running:
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in done:
                    key = running.pop(future)
                    results[key] = future.result()
    statuses = {r["status"] for r in results.values()}
    status = "succeeded" if statuses == {"succeeded"} else "partial" if "succeeded" in statuses else "failed"
    log.logger.info("workflow finished run_id=%s skill=%s status=%s", run_id, workflow.skill, status)
    return {
        "run_id": run_id,
        "skill": workflow.skill,
        "catalog_digest": view.digest,
        "status": status,
        "saved": bool(save or resume),
        "steps": {s.id: results[s.id] for s in workflow.steps},
        "untrusted_fields": ["steps.*.output", "steps.*.error", "steps.*.warnings"],
    }
