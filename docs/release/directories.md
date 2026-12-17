# Distributing Noul Search

Noul Search is a case study for Noul Research’s custom agent service. The project site stays on GitHub Pages. The startup owns the root domain `noulresearch.com`. Leave its DNS and the site's CNAME alone. Both listings should use the same HTTPS endpoint from [site/config.json](../../site/config.json).

## Build and check

Run from a checkout with the project dependencies installed.

```bash
python scripts/build_site.py
python scripts/build_plugins.py
python scripts/build_plugins.py --check
python -m pytest tests/test_directory_plugins.py tests/test_public_connector.py
claude plugin validate ./plugins/noul-search
```

Commit the generated Claude manifest with version and URL changes. The check rebuilds both ZIPs in `build/plugins/` and fails if the Claude manifest is stale. CI runs the check. Release builds attach the two archives alongside the separate skill and desktop bundles with checksums and build provenance.

| Destination | Input | Contents |
|---|---|---|
| OpenAI Plugins | `noul-search-openai.zip` | Codex manifest, icon, skill, remote MCP configuration with explicit anonymous auth, review cases |
| Claude plugin bundle | GitHub folder `plugins/noul-search` | Claude manifest, PNG icon, README and the same skill |
| Claude MCP connector | `connector_url` in site/config.json | Public Streamable HTTP endpoint |
| Other Agent Plugins clients | `noul-search-plugin.zip` | Portable plugin.json, mcp.json and skill |
| Skills-only upload | `noul-search.zip` | Full workflow instructions, requires a separate connector for live searches |

The [portable MCP schema](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json) limits the properties of a Streamable HTTP server. Use the Codex format for [OpenAI's required auth extension](https://developers.openai.com/plugins/deploy/submission). Keep each ZIP intact, including dotfiles. The repository root plugin runs locally and exposes extra tools. Select the hosted folder for Claude directory review.

## Before review

- Verify that the production health version, Pages links, contact channel, icon and connector URL match the release. Confirm the publisher identity and category in each dashboard. Noul Research is the proposed display name. Publishing under an individual identity may require changing the author and listing metadata.
- Review the privacy and terms pages against actual hosting settings, logs, data retention and provider permissions. GitHub Issues is public. Use a real contact address in portal fields that require email. Do not include private information in examples or recordings.
- Describe the product's own work, including deduplication, source passages, integrity signals and the Evidence Meter. Explain which APIs supply records. Verify rights to use them under the [OpenAI guidelines](https://developers.openai.com/plugins/plugin-guidelines) and [Anthropic policy](https://support.claude.com/en/articles/13145358-anthropic-software-directory-policy).
- Test the hosted plugin in a clean client with no local Noul installation. Use public inputs. Record the date, client, tool calls, warnings and actual outcomes. Local tests cannot certify a directory submission.

## OpenAI

1. Open the [Plugins dashboard](https://platform.openai.com/plugins) in the intended organization and project with a verified developer identity. Upload the OpenAI ZIP with the MCP server included on the first upload. Use no authentication.
2. Copy the exact public challenge value from the draft. Set `NOUL_OPENAI_APPS_CHALLENGE` on the public Cloud Run service that serves the submitted MCP URL. Use the Cloud Run environment settings and deploy a revision. This value will be **public**. Never put an API key there. The route is absent when unset or on a private server.
3. Check the portal's challenge URL. For the current connector host the following command should return HTTP 200 with the exact token as plain text, without quotes or a trailing newline. Only verify a hostname you control. If the portal requires a different origin, configure and test a dedicated connector subdomain before updating both listings. The corporate website can keep its own origin.

```bash
curl -fsS https://noul-search-agent-88855752516.us-central1.run.app/.well-known/openai-apps-challenge
```

4. Complete the domain check, connect the server and review the detected read-only tools. Resolve scan findings. Rebuild and upload the package if metadata, skills or cases change.
5. Use the [five positive and three negative cases](../../packaging/directory-review.json) as a recording script. Show the installed plugin, the question, the actual calls and the result for each case. Show source attribution, an inline export, the meter calculation and the boundaries of the read-only profile. Record the real client session, hide account details and add a reviewer-accessible video link in Review details. Confirm reviewer access to the recording.
6. Review the [submission instructions](https://developers.openai.com/plugins/deploy/submission) and release notes. The publisher completes the declarations, submits for review and chooses when to publish after approval.

## Anthropic

Use the same paid organization for both submissions in the [developer portal](https://claude.ai/directory/manage). Follow the [connector checklist](https://claude.com/docs/connectors/building/submission) and [plugin checklist](https://claude.com/docs/plugins/pre-submission-checklist).

1. Submit an **MCP connector** using the public URL with no sign-in. Use the install page for documentation and the privacy and support links from the site. State that the connector reads public records and returns citations in chat. Test every tool in Claude or MCP Inspector before attesting.
2. Submit a **Plugin bundle** from `ernaneDomingues/noul-search-agent`, path `plugins/noul-search`, with a GitHub account that can push. Select the release tag for a fixed version or the default branch for ongoing updates. Validate the folder, check the listing, answer the data-handling questions and review the terms.
3. [Pair the two listings](https://claude.com/docs/directory/publish) using the same endpoint. Review the results of the safety checks before publishing. A successful build or GitHub release does not submit either listing.

### Walkthrough for the 12 hosted tools

Use returned identifiers in later steps. If a provider fails, verify the warning and repeat later before marking retrieval as successful.

| Task | Tools to exercise | Evidence to check |
|---|---|---|
| Narrow “urban heat” and search for field studies on green roofs since 2020 | `clarify_search_scope`, `search_papers`, `suggest_boolean_queries` | Applied filters, relevant records, alternative terms |
| Resolve arXiv 1706.03762 and explain its field | `get_paper`, `detect_paper_domain` | Title, version and classification signals |
| Trace one paper in both directions and find similar papers | `get_paper_references`, `citation_graph`, `related_papers` | Citing and cited works remain distinct from similar ones |
| Locate a methods passage and compare two open papers | `get_fulltext`, `query_fulltexts` | Source, section and abstract fallback |
| Tally supplied classifications and export selected papers | `evidence_meter`, `export_papers` | Counts, weights, exclusions and inline BibTeX |
