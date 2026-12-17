"""Build the hosted Claude directory folder and the OpenAI and Agent Plugins ZIPs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from noul import __version__  # noqa: E402

NAME = "noul-search"
PLUGIN = ROOT / "plugins" / NAME
CLAUDE = PLUGIN / ".claude-plugin/plugin.json"
SKILL = f"skills/{NAME}/SKILL.md"
SITE = ROOT / "site"
SCHEMA = "https://agent-plugins.org/schemas/1.0.0/"
DESCRIPTION = (
    "Search six scholarly sources, trace citations and read open papers. "
    "Use the Evidence Meter to summarize how selected studies weigh in on a question. "
    "Coverage depends on source availability. The public connector is read-only."
)


def dump(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def manifests(cfg: dict) -> tuple[dict, dict, dict]:
    url = cfg["connector_url"]
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
        or any(ch.isspace() for ch in url)
    ):
        raise ValueError("Use a public HTTPS connector URL without credentials, query or fragment")
    site = cfg["website"].rstrip("/") + "/"
    base = {
        "name": NAME,
        "version": __version__,
        "description": DESCRIPTION,
        "author": {"name": "Noul Research", "url": site},
        "homepage": site,
        "repository": cfg["repository"],
        "license": "Apache-2.0",
    }
    claude = {
        **base,
        "displayName": "Noul Search",
        "privacyPolicyUrl": site + "privacy.html",
        "mcpServers": {"noul": {"type": "http", "url": url}},
    }
    interface = {
        "displayName": claude["displayName"],
        "shortDescription": "Search scientific papers",
        "longDescription": DESCRIPTION,
        "developerName": base["author"]["name"],
        "category": "Productivity",
        "capabilities": ["Search papers", "Read open passages", "Export citations"],
        "websiteURL": site,
        "supportURL": site + "support.html",
        "privacyPolicyURL": claude["privacyPolicyUrl"],
        "termsOfServiceURL": site + "terms.html",
        "logo": "./assets/noul.svg",
        "composerIcon": "./assets/noul.svg",
        "brandColor": "#FF5500",
        "defaultPrompt": [
            "Find studies on green roofs and urban cooling since 2020.",
            "Explain scaled dot-product attention using passages from arXiv 1706.03762.",
            "Export DOI 10.1038/nature14539 as BibTeX.",
        ],
    }
    cases = json.loads((ROOT / "packaging/directory-review.json").read_text(encoding="utf-8"))
    settings = {
        "review": {"test_cases": cases, "commerce": False},
        "publication": {
            "release_notes": f"Noul Search {__version__} bundles the research skill and public read-only connector."
        },
    }
    codex = {
        **base,
        "skills": "./skills/",
        "mcpServers": "./.mcp.json",
        "interface": interface,
        "extensions": {"com.openai": settings},
    }
    portable = {"$schema": SCHEMA + "plugin.schema.json", **base}
    return claude, codex, portable


def archive(path: Path, files: dict[str, str]) -> None:
    # Fixed timestamps, permissions and line endings across build hosts.
    with ZipFile(path, "w") as bundle:
        for name, content in files.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, content, compress_type=ZIP_DEFLATED)


def build(out: Path, *, check: bool) -> Path:
    cfg = json.loads((SITE / "config.json").read_text(encoding="utf-8"))
    claude, codex, portable = manifests(cfg)
    if check:
        if not CLAUDE.is_file() or CLAUDE.read_text(encoding="utf-8") != dump(claude):
            raise SystemExit("Stale Claude manifest. Run python scripts/build_plugins.py")
    else:
        CLAUDE.parent.mkdir(parents=True, exist_ok=True)
        CLAUDE.write_text(dump(claude), encoding="utf-8", newline="\n")

    # The neutral MCP schema forbids OpenAI's required per-server auth extension.
    # Ship the Codex format for OpenAI review and a strict Agent Plugins ZIP for other clients.
    url = cfg["connector_url"]
    remote = {"type": "streamable-http", "url": url}
    mcp = {"$schema": SCHEMA + "mcp.schema.json", "mcpServers": {"noul": remote}}
    openai = {"url": url, "extensions": {"com.openai": {"auth": {"type": "none"}}}}
    skill = (PLUGIN / SKILL).read_text(encoding="utf-8")
    out.mkdir(parents=True, exist_ok=True)
    archive(out / "noul-search-plugin.zip", {"plugin.json": dump(portable), "mcp.json": dump(mcp), SKILL: skill})
    archive(
        out / "noul-search-openai.zip",
        {
            ".codex-plugin/plugin.json": dump(codex),
            ".mcp.json": dump({"mcpServers": {"noul": openai}}),
            SKILL: skill,
            "assets/noul.svg": (SITE / "favicon.svg").read_text(encoding="utf-8"),
        },
    )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail on a stale Claude manifest instead of updating it")
    parser.add_argument("--out", type=Path, default=ROOT / "build/plugins", help="ZIP output directory")
    args = parser.parse_args()
    print(build(args.out, check=args.check))
