"""Discover data-only skill packages and resolve a profile-scoped catalog snapshot."""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from graphlib import TopologicalSorter
from importlib import resources
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Operation(BaseModel, frozen=True):
    model_config = ConfigDict(extra="forbid")
    tool: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    instruction: str = Field(min_length=1)


class Skill(BaseModel, frozen=True):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    intents: tuple[str, ...] = Field(min_length=1)
    requires: tuple[str, ...] = ()
    operations: tuple[Operation, ...] = Field(min_length=1)
    inputs: str = Field(min_length=1)
    outcome: str = Field(min_length=1)


def _tokens(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text.casefold())
    return set(re.findall(r"[a-z0-9]+", "".join(c for c in plain if not unicodedata.combining(c))))


@dataclass(frozen=True)
class Catalog:
    skills: tuple[Skill, ...]
    digest: str

    @classmethod
    def load(cls, tools: Collection[str], extra: Path | None = None) -> Catalog:
        roots = [resources.files("noul.skills")]
        if extra is not None:
            if not extra.is_absolute() or not extra.is_dir():
                raise ValueError("NOUL_SKILL_DIR must be an absolute directory")
            roots.append(extra)
        entries = (
            Skill.model_validate_json(p.read_bytes())
            for root in roots
            for p in root.iterdir()
            if p.name.endswith(".json") and p.is_file()
        )
        return cls.build(entries, tools)

    @classmethod
    def build(cls, entries: Iterable[Skill], tools: Collection[str]) -> Catalog:
        skills = tuple(sorted(entries, key=lambda skill: skill.id))
        by_id = {skill.id: skill for skill in skills}
        if len(skills) != len(by_id):
            raise ValueError("Duplicate skill id in catalog")

        known_tools = set(tools)
        for skill in skills:
            names = [op.tool for op in skill.operations]
            if set(names) - known_tools or len(names) != len(set(names)):
                raise ValueError(f"Unknown or duplicate tool in skill {skill.id}")
            if set(skill.requires) - by_id.keys():
                raise ValueError(f"Unknown skill dependency in {skill.id}")
        order = TopologicalSorter({s.id: s.requires for s in skills}).static_order()
        digest = hashlib.sha256("\n".join(s.model_dump_json() for s in skills).encode()).hexdigest()
        return cls(tuple(by_id[key] for key in order), digest)

    def view(self, tools: Collection[str]) -> SkillView:
        return SkillView(self, tools)


class SkillView:
    """Only expose procedures whose dependencies and at least one operation are available."""

    def __init__(self, catalog: Catalog, tools: Collection[str]):
        self.digest = catalog.digest

        self.skills: dict[str, Skill] = {}
        for skill in catalog.skills:
            ops = tuple(op for op in skill.operations if op.tool in tools)
            if ops and all(dep in self.skills for dep in skill.requires):
                self.skills[skill.id] = skill.model_copy(update={"operations": ops})

        self._labels = {
            skill.id: tuple(_tokens(label) for label in (*skill.intents, skill.id, skill.title))
            for skill in self.skills.values()
        }

    def listing(self, intent: str = "", offset: int = 0, limit: int = 20) -> dict:
        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("offset must be nonnegative and limit must be between 1 and 100")
        query = _tokens(intent)
        matches = []
        for skill in self.skills.values():
            score = max((len(words) for words in self._labels[skill.id] if words <= query), default=0)
            if not intent or score:
                matches.append((score, skill))
        matches.sort(key=lambda item: (-item[0], item[1].id))
        page = matches[offset : offset + limit]
        return {
            "catalog_digest": self.digest,
            "total": len(matches),
            "next_offset": offset + limit if offset + limit < len(matches) else None,
            "skills": [{"id": s.id, "version": s.version, "title": s.title, "goal": s.goal} for _, s in page],
        }

    def plan(self, skill_id: str) -> dict:
        if skill_id not in self.skills:
            raise ValueError(f"Unknown or unavailable skill: {skill_id}")
        needed = {skill_id}
        for key, skill in reversed(self.skills.items()):
            if key in needed:
                needed.update(skill.requires)
        return {
            "catalog_digest": self.digest,
            "skill": skill_id,
            "steps": [s.model_dump(mode="json") for key, s in self.skills.items() if key in needed],
        }


def installed(tools: Collection[str]) -> Catalog:
    location = os.environ.get("NOUL_SKILL_DIR")
    return Catalog.load(tools, Path(location) if location else None)
