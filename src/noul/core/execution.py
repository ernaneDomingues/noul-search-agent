"""Correlation context passed through ordinary tool calls and worker threads."""

from contextvars import ContextVar

run_id: ContextVar[str | None] = ContextVar("noul_run_id", default=None)
step_id: ContextVar[str | None] = ContextVar("noul_step_id", default=None)
