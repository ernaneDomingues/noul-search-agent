"""Render the built-in workflows as portable Agent Skills, without any local state."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from noul import __version__, registry
from noul.core import catalog

ROUTER = "noul-search"
GUIDES = ("search", "review", "writing", "submission")


def router_files(assets: Path, cli: str = "noul") -> dict[str, str]:
    """Share the same allowlist between native installs and portable ZIPs."""
    root = assets / "skills" / ROUTER
    files = {}
    for filename in ("SKILL.md", *(f"references/{guide}.md" for guide in GUIDES)):
        text = (root / filename).read_text(encoding="utf-8")
        files[filename] = text.replace("`noul ", f"`{cli} ")
    files["SKILL.md"] = files["SKILL.md"].rstrip() + f"\n\n<!-- noul-runtime {__version__} -->\n"
    return files


def specialist_name(key: str) -> str:
    # The general router already owns the name noul-search.
    return "noul-literature-search" if key == "search" else f"noul-{key}"


def procedure_markdown(steps: list[dict]) -> str:
    """Keep CLI previews and standalone skill instructions in sync."""
    sections = []
    for step in steps:
        operations = [f"- `{op['tool']}` — {op['instruction']}" for op in step["operations"]]
        sections.extend([f"## {step['title']} (`{step['id']}`)", "\n".join(operations), step["outcome"]])
    return "\n\n".join(sections)


def _specialist(view: catalog.SkillView, key: str, router: str) -> tuple[str, str]:
    """A focused skill can be uploaded alone, including all its prerequisite instructions."""
    steps = view.plan(key)["steps"]
    skill = view.skills[key]
    name = specialist_name(key)
    description = f"{skill.title}. {skill.goal} Use for {', '.join(skill.intents)}."
    shared, end, _ = router.partition("<!-- noul:shared:end -->")
    _, start, common = shared.partition("<!-- noul:shared:start -->")
    if not start or not end or not common.strip():
        raise ValueError("Missing shared instructions in noul-search/SKILL.md")
    sections = [
        f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---",
        f"# {skill.title}",
        f"{skill.goal}\n\n**Inputs**  \n{skill.inputs}",
        common.strip(),
        "Use only the steps relevant to the request. Skip prerequisites already covered by the supplied material.",
        procedure_markdown(steps),
        f"<!-- noul-runtime {__version__} / {key} {skill.version} -->",
    ]
    return name, "\n\n".join(sections) + "\n"


def _archive(directory: Path, name: str, files: dict[str, str]) -> Path:
    """Publish a complete ZIP, with fixed timestamps and one top-level skill directory."""
    directory.mkdir(parents=True, exist_ok=True)
    dst = directory / f"{name}.zip"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        with ZipFile(tmp, "w") as archive:
            for relative, text in files.items():
                entry = ZipInfo(f"{name}/{relative}")
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, text, compress_type=ZIP_DEFLATED)
        tmp.chmod(0o644)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    return dst


def pack(assets: Path, directory: Path, key: str | None = None, *, include_all: bool = False) -> list[Path]:
    if key is not None and include_all:
        raise ValueError("Choose a single skill ID or --all")
    files = router_files(assets)
    paths = []
    if key is None:
        paths.append(_archive(directory, ROUTER, files))
    if key is not None or include_all:
        # Operator-supplied instructions may be private. Only distribute reviewed built-ins.
        view = catalog.Catalog.load(registry.TOOLS).view(registry.TOOLS)
        for skill_id in [key] if key is not None else sorted(view.skills):
            name, body = _specialist(view, skill_id, files["SKILL.md"])
            paths.append(_archive(directory, name, {"SKILL.md": body}))
    return paths
