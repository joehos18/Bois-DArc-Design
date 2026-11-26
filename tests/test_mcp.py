"""cozy-mcp speaks MCP over stdio and its tools come from the engine's own /api."""
import json
import os
import subprocess
import sys
import threading
import unittest

from common import ROOT, cleanup, temp_engine
from cozy import server


class Mcp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.srv = server.serve(port=0, engine=cls.eng)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        env = dict(os.environ, COZY_PORT=str(cls.srv.server_port))
        cls.p = subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", "cozy_mcp.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 text=True, env=env, creationflags=0x08000000)

    @classmethod
    def tearDownClass(cls):
        cls.p.kill()
        cls.srv.shutdown()
        cleanup(cls.dir)

    def rpc(self, i, method, params=None):
        self.p.stdin.write(json.dumps(dict(jsonrpc="2.0", id=i, method=method, params=params or {})) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def test_handshake_tools_and_calls(self):
        r = self.rpc(1, "initialize", dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="test", version="0")))
        self.assertEqual(r["result"]["serverInfo"]["name"], "cozy-mcp")
        self.p.stdin.write(json.dumps(dict(jsonrpc="2.0", method="notifications/initialized")) + "\n"); self.p.stdin.flush()
        tools = {t["name"]: t for t in self.rpc(2, "tools/list")["result"]["tools"]}
        for n in ("cozy_tree", "cozy_cam_tree", "cozy_set_parameter", "cozy_relief_library", "cozy_motion_check"):
            self.assertIn(n, tools)
        self.assertIn("[write", tools["cozy_set_parameter"]["description"])
        self.assertFalse(any("masso" in n.lower() for n in tools))
        m = self.rpc(31, "tools/call", dict(name="cozy_masso_send", arguments=dict(dest_nc="X")))["result"]
        self.assertTrue(m["isError"])                                  # hidden AND refused by name (Joe's click only)
        self.assertIn("Joe's click only", m["content"][0]["text"])
        h = self.rpc(3, "tools/call", dict(name="cozy_health", arguments={}))["result"]
        self.assertFalse(h["isError"])
        self.assertTrue(json.loads(h["content"][0]["text"])["ok"])
        e = self.rpc(4, "tools/call", dict(name="cozy_tree", arguments=dict(doc="No Such Doc")))["result"]
        self.assertTrue(e["isError"])
        bad = self.rpc(5, "nope/nope")
        self.assertIn("error", bad)


if __name__ == "__main__":
    unittest.main()
