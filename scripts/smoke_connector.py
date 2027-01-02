"""Check a public Noul deployment against the installed package and its research profile."""

import argparse

import httpx

from noul import __version__
from noul.server.common import visible_tools


def check(client, version):
    health = client.get("/health").raise_for_status().json()
    if health.get("status") != "ok" or health.get("version") != version:
        raise RuntimeError(f"expected healthy Noul {version}, got {health}")

    headers = {"Accept": "application/json, text/event-stream"}

    def request(number, method, params):
        body = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
        reply = client.post("/mcp", json=body, headers=headers).raise_for_status().json()
        if reply.get("id") != number or "error" in reply or "result" not in reply:
            raise RuntimeError(f"invalid MCP reply to {method}")
        return reply["result"]

    init = request(
        1,
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": __version__}},
    )
    if init["serverInfo"]["version"] != version or "resources" in init["capabilities"]:
        raise RuntimeError("unexpected MCP version or exposed resources")
    headers["MCP-Protocol-Version"] = init["protocolVersion"]
    client.post(
        "/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"}
    ).raise_for_status()
    listing = request(2, "tools/list", {})
    expected = {t["name"] for t in visible_tools("research", allow_write=False, public=True)}
    names = [tool["name"] for tool in listing["tools"]]
    if set(names) != expected or len(names) != len(expected) or listing.get("nextCursor"):
        raise RuntimeError(f"unexpected public catalog: {names}")
    for tool in listing["tools"]:
        hints = tool.get("annotations") or {}
        if hints.get("readOnlyHint") is not True or hints.get("destructiveHint") is not False:
            raise RuntimeError(f"unexpected write permissions for {tool['name']}")

    result = request(3, "tools/call", {"name": "evidence_meter", "arguments": {"items": [{"stance": "supportive"}]}})
    if result.get("isError") or result["structuredContent"]["total_papers"] != 1:
        raise RuntimeError("unexpected evidence_meter result")
    print(f"ok: Noul {version}, {len(names)} read-only tools, evidence_meter passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="service root, without /mcp")
    parser.add_argument("--expect-version", default=__version__)
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=30) as client:
        check(client, args.expect_version)
