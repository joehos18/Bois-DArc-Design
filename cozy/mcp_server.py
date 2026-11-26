"""cozy-mcp (plan 3d-1): the Cozy engine as an MCP server for any Claude session (stdio, JSON-RPC 2.0, one message per line).
It wraps the local HTTP engine (starting it hidden if needed); the tool list comes from the engine's own /api, so a new Claude session
learns every command, its read/write kind and its help on connect. Calls are made as caller "Claude" (writes need Claude to hold the
document lock, like everyone else). There is no tool for the Masso or the REMOVABLE_USB_DRIVE: the engine's Send to Masso commands (10-19) are
Joe's click only, so they are left off the list and refused by name here (the engine also refuses a live send from anyone but Joe).

Run:  python -m cozy.mcp_server          (from the cozycad folder; or scripts/cozy_mcp.py from anywhere)"""
import json
import sys

from . import client as cz

PROTOCOL = "2025-06-18"
SKIP = {"wait"}                      # blocking; MCP callers poll job_status instead


def joes_only(name):
    """Commands no agent gets: anything that sends to the Masso or the stick."""
    n = name.lower()
    return "masso" in n or "REMOVABLE_USB_DRIVE" in n


def tool_list():
    api = cz.Client("Claude").api()
    tools = []
    for name, c in sorted(api["commands"].items()):
        if name in SKIP or joes_only(name):
            continue
        props = {a: {"description": a} for a in c["args"] if a not in ("params",)}
        desc = f"[{c['kind']}{', returns a job id' if c.get('job') else ''}] {c['help']}"
        if c["kind"] == "write":
            desc += " (needs the document locked by Claude: call cozy_lock first)"
        tools.append(dict(name="cozy_" + name, description=desc[:1000],
                          inputSchema=dict(type="object", properties=props, additionalProperties=True)))
    return tools


def handle(msg, client):
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        return dict(protocolVersion=params.get("protocolVersion", PROTOCOL), capabilities=dict(tools={}),
                    serverInfo=dict(name="cozy-mcp", version="1.0"),
                    instructions="Bois D'Arc Design engine (Our Cozy Shop). Reads never change anything; writes need cozy_lock first. "
                                 "Long commands return a job id: poll cozy_job_status. Nothing here can reach the Masso.")
    if method == "ping":
        return {}
    if method == "tools/list":
        return dict(tools=tool_list())
    if method == "tools/call":
        name = params.get("name", "")
        if not name.startswith("cozy_"):
            raise KeyError(f"unknown tool {name}")
        if joes_only(name[5:]):
            return dict(content=[dict(type="text", text=f"PermissionError: {name} is Joe's click only - agents never send to the Masso")],
                        isError=True)
        try:
            res = client.call(name[5:], **(params.get("arguments") or {}))
            return dict(content=[dict(type="text", text=json.dumps(res, default=str)[:200000])], isError=False)
        except cz.CozyError as e:
            return dict(content=[dict(type="text", text=f"{e.kind or 'Error'}: {e}")], isError=True)
    if mid is None:
        return None                   # a notification (e.g. notifications/initialized)
    raise KeyError(f"method not found: {method}")


def main():
    cz.ensure_engine()
    client = cz.Client("Claude")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        try:
            out = handle(msg, client)
            if msg.get("id") is not None:
                reply = dict(jsonrpc="2.0", id=msg["id"], result=out)
            else:
                continue
        except Exception as e:
            if msg.get("id") is None:
                continue
            reply = dict(jsonrpc="2.0", id=msg["id"], error=dict(code=-32601 if "not found" in str(e) else -32000, message=str(e)))
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
