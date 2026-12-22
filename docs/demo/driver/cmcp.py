"""Call the canopy plugin's MCP tools as a Claude Code session does: the plugin's own stdio server
(plugin/mcp_server/server.py, as plugin/.mcp.json starts it), with a persona's agent token and a session id.

    python cmcp.py --as rahul@shop.example.com --session s-rahul-1 TOOL '{"json": "args"}' [--save FILE]
    python cmcp.py --as … --list            # the tools the server offers

Run it with the plugin's own Python (plugin/.venv/bin/python): it needs fastmcp, as the server does.

Prints what Claude Code shows a session of the result: the JSON of its structured content when it has one, else its
text (an error's text when the tool raised). --save writes the same to FILE, for the hub's `--answer FILE`.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from api import AGENT_TOKENS as AGENTS, BASE, DASHBOARD, REPO, WORK, call as rest  # noqa: E402

PLUGIN = REPO / "plugin"
PY = Path(os.environ.get("CANOPY_PLUGIN_PYTHON") or PLUGIN / ".venv" / "bin" / "python")
LOG = WORK / "mcp-calls.jsonl"


def agent_token(email: str, label: str | None = None, **scope: Any) -> str:
    """The persona's agent token (minted once per label through POST /auth/agent-token, as the Agent Setup page
    does), kept in the work folder."""
    label = label or f"{email.split('@')[0]}-demo"
    WORK.mkdir(parents=True, exist_ok=True)
    kept = json.loads(AGENTS.read_text()) if AGENTS.exists() else {}
    if label in kept:
        return str(kept[label])
    status, made = rest("POST", "/auth/agent-token", {"label": label, **scope}, as_=email)
    if status != 200:
        raise SystemExit(f"agent token for {email}: {status} {made}")
    kept[label] = made["access_token"]
    AGENTS.write_text(json.dumps(kept))
    return str(made["access_token"])


async def _call(env: dict[str, str], calls: list[tuple[str, dict[str, Any]]], listing: bool = False) -> list[Any]:
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    transport = StdioTransport(command=str(PY), args=[str(PLUGIN / "mcp_server" / "server.py")], env=env,
                               keep_alive=False)
    out: list[Any] = []
    async with Client(transport) as client:
        if listing:
            return [sorted(tool.name for tool in await client.list_tools())]
        for name, args in calls:
            result = await client.call_tool(name, args, raise_on_error=False)
            out.append(result)
    return out


def shown(result: Any) -> tuple[str, bool]:
    """What Claude Code gives the session: structured content's JSON when there is one, else the text."""
    failed = bool(getattr(result, "is_error", False))
    structured = getattr(result, "structured_content", None)
    if structured is not None and not failed:
        return json.dumps(structured, ensure_ascii=False), failed
    return "".join(getattr(block, "text", "") for block in (result.content or [])), failed


def env_for(email: str, session: str, label: str | None = None, token: str | None = None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("CANOPY_", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PLUGIN_"))}
    env.update(CANOPY_API_BASE_URL=BASE, CANOPY_API_TOKEN=token or agent_token(email, label),
               CANOPY_DASHBOARD_URL=DASHBOARD, CLAUDE_CODE_SESSION_ID=session,
               CANOPY_AGENT_LABEL=label or f"{email.split('@')[0]}-laptop", CANOPY_AGENT_RUNNER="interactive")
    return env


def tool(email: str, session: str, name: str, args: dict[str, Any] | None = None, *, label: str | None = None,
         token: str | None = None) -> tuple[str, bool]:
    """One tool call in `session` as `email`'s agent token: (what the session is shown, whether it failed)."""
    (result,) = asyncio.run(_call(env_for(email, session, label, token), [(name, args or {})]))
    text, failed = shown(result)
    with LOG.open("a") as log:
        log.write(json.dumps({"as": email, "session": session, "call": name, "args": args or {}, "failed": failed,
                              "answer": text[:20000]}) + "\n")
    return text, failed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as", dest="email", required=True)
    parser.add_argument("--session", default="s-demo-1")
    parser.add_argument("--label")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--save")
    parser.add_argument("--max", type=int, default=6000)
    parser.add_argument("tool", nargs="?")
    parser.add_argument("args", nargs="?", default="{}")
    ns = parser.parse_args()
    if ns.list:
        (names,) = asyncio.run(_call(env_for(ns.email, ns.session, ns.label), [], listing=True))
        print(len(names), "tools")
        print("\n".join(names))
        return 0
    text, failed = tool(ns.email, ns.session, ns.tool, json.loads(ns.args), label=ns.label)
    if ns.save:
        Path(ns.save).write_text(text, encoding="utf-8")
    try:
        text = json.dumps(json.loads(text), indent=1, ensure_ascii=False)
    except ValueError:
        pass
    print(("FAILED\n" if failed else "") + (text if len(text) <= ns.max else text[:ns.max] + f"\n… ({len(text)} chars)"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
