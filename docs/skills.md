# Scientific skills

Noul ships 17 versioned scientific procedures. A procedure identifies the evidence to collect, its inputs, the operations available on the current connection, and the criteria the host should use to evaluate the result. The host model writes the scientific judgment.

## Install the workflow

For everyday use, start with **noul-search**. This single skill selects the relevant guide for literature search, paper review, writing or submission. A focused package is useful when a team needs only one task, such as claim checking. Installing every package together can cause competing matches.

Run these commands from a checkout with `uv run noul` in place of `noul` if your installed release predates this feature.

```bash
noul install codex claude --dry-run
noul install codex claude
noul install codex claude --check
```

Start a new session. Ask the assistant to use Noul to frame a broad question such as “LLM quantization”. The scope tool can return clarification questions without network access.

| Client | Instructions | Access to tools |
|---|---|---|
| [Codex](https://learn.chatgpt.com/docs/build-skills) | New installations use `~/.agents/skills/noul-search`. Existing installations in `~/.codex/skills/noul-search` are refreshed in place. | Full install registers MCP and refreshes Noul's managed block in `~/.codex/AGENTS.md`. |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/noul-search` or the repository's Claude Code plugin | Use either the full installer or the plugin to register MCP. |
| [Claude Desktop or Claude.ai](https://support.claude.com/en/articles/12512180-use-skills-in-claude) | Upload the ZIP under Plugins, or Customize → Skills on older layouts. | Desktop can use the local `.mcpb` extension or `noul install claude-desktop`. Use one to avoid duplicate servers. Claude.ai needs a remote connection. |
| [ChatGPT](https://help.openai.com/en/articles/20001066-skills-in-chatgpt) | If enabled, open Plugins → Skills → Add → Upload from your computer. If the uploader requires a different format, use the editor with the extracted instructions and references. | Connect a permitted remote Noul MCP app for live retrieval. Availability depends on the account and workspace. |
| Other clients | Extract the named folder under the client's Agent Skills directory. | Use MCP over stdio, the CLI, or the HTTP server. |

For local clients with their own MCP configuration, use `noul install codex --skill-only`. This also works with explicit targets `claude`, `copilot` and `antigravity`. Repeat the same options with `--check` or `--uninstall` to inspect or remove just those instructions. The full installer also supports `gemini`, `vscode`, `cursor` and `claude-desktop`. For a project-local skill, unpack the ZIP under `.agents/skills/` or `.claude/skills/` in that project.

## Build portable packages

```bash
noul skill pack                     # dist/skills/noul-search.zip
noul skill pack review              # dist/skills/noul-review.zip
noul skill pack --all --out dist/skills
```

Each ZIP contains one directory with a matching `SKILL.md`. The main package includes four reference guides. A specialized package embeds the steps from its manifest and prerequisites. The procedure `search` builds `noul-literature-search.zip` to keep the main name distinct. Rebuilding replaces ZIPs of the same name. Only built-in procedures are packaged. Operator extensions, evaluation fixtures, client paths, credentials, caches and research data stay out of the archives.

**What works without a server?** You can compare supplied passages, check a draft against attached results or plan a review. The instructions tell the assistant to disclose missing sources and tools. Live searches, integrity lookups and the Evidence Meter require Noul through MCP or the CLI. The public connector is read-only. Use the [installation page](https://ernanedomingues.github.io/noul-search-agent/install.html) for connection options.

## Discover a procedure

```bash
noul skill list --intent "check numbers" --pretty
noul skill show claims --pretty
noul tool verify_paper_claims --schema
noul skill run scope --args '{"query":"LLM quantization"}'
```

Omit `--pretty` for JSON. Inspect a tool's input schema before passing a JSON object on stdin with `noul tool NAME --args -`. The first command matches a task against English and Portuguese intent labels. Ties have a stable order. Open a candidate by ID to get its prerequisites, operations and expected outcome. Different hosts can consume the same JSON plan. A broad question passed to the scope skill returns clarification questions to the host.

| Interface | Discovery and execution |
|---|---|
| CLI | `skill list`, `skill show`, `skill run`, `skill runs`, `skill resume` |
| MCP stdio or Streamable HTTP | Use the `noul-skill` prompt with optional `intent` or `id`, then use the connection's existing tool calls. The `noul-research`, `noul-review` and `noul-write` prompts assemble their instructions from the same catalog. |
| REST | `GET /skills?intent=search` lists candidates. `GET /skills/search` returns the procedure. Invoke individual operations via `POST /tools/{name}` using the advertised argument schema. |
| Clients with a shell | Run the CLI and pass the relevant result to the host. In Aider, for example, use `/run noul skill show claims`. |

The catalog lists 20 results per page by default. Pass `offset` and `limit` (1–100) in the MCP prompt or HTTP query, or use `--offset` and `--limit` with the CLI. Follow `next_offset` until it is null. Remote views apply the same profile and permissions as tool discovery. A public connector omits private project procedures. Authentication, argument limits and write checks are enforced again by each existing tool endpoint.

## Execute a local workflow

`skill run ID --args JSON` runs the first operation of the selected procedure if it is read-only. Use the individual tool for a write, such as a requested Zotero export. For another operation or a composition, supply `--steps`. Each step has a unique ID, a tool from the procedure or its prerequisites, and tool arguments. Optional `after` dependencies impose order. A binding selects a typed value from an earlier output using JSON object keys and zero-based array indexes. Its source is an implicit dependency.

This example refines the query and passes it to the query-expansion tool. Both tools work offline.

```bash
noul skill run scope --save --steps - <<'JSON'
[
  {"id":"frame","tool":"clarify_search_scope","args":{"query":"LLM quantization","answers":{"q1":2,"q2":2,"q3":1}}},
  {"id":"variants","tool":"suggest_boolean_queries","bindings":{"query":{"step":"frame","path":["refined_query"]}}}
]
JSON
```

Independent reads run serially by default. Set `--workers 2` to overlap two independent reads in one process, up to eight workers and 64 steps per run. The executor validates the graph before starting, applies tool schemas to resolved inputs, preserves result order, and skips descendants of a failed step. The JSON status is `succeeded`, `partial` or `failed`. A partial or failed run exits with status 1. Inspect each tool's own warnings, excerpts and confidence fields for scientific completeness. Use the individual tools for requested writes, including searches that log into a project.

With `--save`, the workflow definition and successful step outputs are kept in `skill-runs.sqlite3` inside the local Noul data directory. These may contain unpublished research. `noul skill runs` shows the most recent 50 runs for the current workspace, including interrupted runs. `noul skill resume RUN_ID` reuses committed results, retries unfinished reads and checks the runtime version and catalog digest. Two simultaneous resumes may repeat a read, but downstream steps see one committed result. The journal is local and retains entries across sessions. Use the ordinary profile-specific MCP or REST operations for remote execution. `NOUL_LOG_LEVEL=INFO` records run, step, tool and duration without query text.

## Share a skill between installations

Only load trusted instructions that may be disclosed to clients of this server. Copy a JSON manifest from `src/noul/skills/` into an operator-managed directory and give it a new ID. Set `NOUL_SKILL_DIR` to the absolute directory on each installation. Each CLI invocation and server startup loads the built-in and additional manifests in a single snapshot. Restart a server to adopt an updated catalog. A malformed manifest, unknown tool, duplicate ID, missing dependency or cycle rejects that snapshot. The manifest describes procedures using tools already installed on the runtime.

Manifests carry an ID, semantic version, title, goal, activation labels, input and outcome descriptions, prerequisite skill IDs and ordered tool instructions. Keep the first operation suitable as a standalone default. Skill authors should increment the version when changing behavior and exercise their examples across profiles. Pin the deployed manifest set for projects that must resume on the same catalog.

To check an installed host's managed instructions and configuration, run `noul install codex --check` (replace `codex` with the installed target). Exit 1 identifies missing or outdated files. Running `noul install codex` refreshes the generated CLI fallback and the installed router. The check and the repair use the selected runtime and runner.
