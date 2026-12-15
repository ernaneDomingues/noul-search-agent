"""Opt-in local workflow checkpoints, separate from the evictable response cache."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from noul import config


@contextmanager
def _connection(*, create: bool = False) -> Iterator[sqlite3.Connection]:
    path = config._cache_dir() / "skill-runs.sqlite3"
    if create:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
    elif not path.is_file():
        raise ValueError("Unknown saved run")
    conn = sqlite3.connect(path, timeout=15)
    try:
        with conn:
            conn.execute("PRAGMA foreign_keys=ON")
            if create:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, workspace TEXT NOT NULL, spec TEXT NOT NULL)"
                )
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS results (run_id TEXT REFERENCES runs(id), step TEXT, "
                    "payload TEXT NOT NULL, PRIMARY KEY(run_id, step))"
                )
            yield conn
    finally:
        conn.close()


def start(run_id: str, spec: dict) -> None:
    with _connection(create=True) as conn:
        conn.execute("INSERT INTO runs VALUES (?, ?, ?)", (run_id, config.get_config()["workspace"], json.dumps(spec)))


def recover(run_id: str) -> tuple[dict, dict]:
    with _connection() as conn:
        row = conn.execute(
            "SELECT spec FROM runs WHERE id=? AND workspace=?", (run_id, config.get_config()["workspace"])
        ).fetchone()
        if row is None:
            raise ValueError("Unknown saved run")
        rows = conn.execute("SELECT step, payload FROM results WHERE run_id=?", (run_id,))
        return json.loads(row[0]), {step: json.loads(value) for step, value in rows}


def complete(run_id: str, step: str, payload: dict) -> dict:
    # Concurrent readers may repeat a read. They observe the same committed checkpoint before using it downstream.
    with _connection() as conn:
        conn.execute("INSERT OR IGNORE INTO results VALUES (?, ?, ?)", (run_id, step, json.dumps(payload)))
        row = conn.execute("SELECT payload FROM results WHERE run_id=? AND step=?", (run_id, step)).fetchone()
        return json.loads(row[0])


def recent() -> list[dict]:
    if not (config._cache_dir() / "skill-runs.sqlite3").is_file():
        return []
    with _connection() as conn:
        rows = conn.execute(
            "SELECT id, spec, (SELECT COUNT(*) FROM results WHERE run_id=runs.id) FROM runs "
            "WHERE workspace=? ORDER BY rowid DESC LIMIT 50",
            (config.get_config()["workspace"],),
        )
        runs = []
        for run_id, raw, done in rows:
            workflow = json.loads(raw)["workflow"]
            runs.append(
                {"run_id": run_id, "skill": workflow["skill"], "completed": done, "total": len(workflow["steps"])}
            )
        return runs
