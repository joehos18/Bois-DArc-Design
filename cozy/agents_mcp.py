"""An MCP client for the `cozy` MCP server, the way an AI agent uses it (10-19-2026, several agents at once).

    a = McpAgent("GPT", connect="127.0.0.1:7878")      # solidcraft-cli mcp --connect 127.0.0.1:7878 --agent GPT
    a.tool("execute", command="solid.box", params={...})
    a.tool("screenshot", path=r"C:\\...\\gpt.png")

Each agent is its own MCP server process (as Claude Code, Codex and OpenClaw start them): the window gives it its own tab and
the engine sees it by name. Used by scripts/agents_proof.py and the tests; an agent's own client (Claude Code, Codex, OpenClaw)
speaks the same JSON-RPC over stdio."""
import json
import os
import subprocess
import threading

CLI = os.environ.get("COZY_SOLIDCRAFT_CLI", r"/path/to/workspace\Tools\cozycad-sc\solidcraft-cli.exe")
NOWIN = 0x08000000


class McpError(RuntimeError):
    pass


class McpAgent:
    def __init__(self, agent, connect=None, cli=CLI, allow=(), env=None):
        args = [cli, "mcp", "--agent", agent]
        if connect:
            args += ["--connect", connect]
        for d in allow:
            args += ["--allow-path", d]
        self.agent, self.n, self.lock = agent, 0, threading.Lock()
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     creationflags=NOWIN, env=dict(os.environ, **(env or {})))
        self.stderr = []
        threading.Thread(target=self._drain, daemon=True).start()
        init = self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": f"cozy-agent-{agent}", "version": "1"}})
        self.instructions = init.get("instructions", "")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _drain(self):
        for line in self.proc.stderr:
            self.stderr.append(line.decode("utf-8", "replace").rstrip())

    def _send(self, msg):
        self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        self.proc.stdin.flush()

    def _rpc(self, method, params):
        with self.lock:
            self.n += 1
            self._send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    raise McpError(f"{self.agent}: the MCP server ended ({' | '.join(self.stderr[-5:])})")
                m = json.loads(line)
                if m.get("id") == self.n:
                    break
        if "error" in m:
            raise McpError(f"{self.agent} {method}: {m['error']}")
        return m["result"]

    def tool(self, tool_name, **arguments):
        """call a tool; returns its JSON result (parsed when it is JSON text); raises McpError when the tool reports an error"""
        r = self._rpc("tools/call", {"name": tool_name, "arguments": arguments})
        texts = [c.get("text", "") for c in r.get("content", []) if c.get("type") == "text"]
        out = "\n".join(texts)
        if r.get("isError"):
            raise McpError(f"{self.agent} {tool_name}: {out}")
        try:
            return json.loads(out)
        except (ValueError, TypeError):
            return out

    def ex(self, command, **params):
        return self.tool("execute", command=command, params=params)

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(10)
        except Exception:
            self.proc.kill()
