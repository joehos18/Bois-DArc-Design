"""The local engine door. A caller who hangs up must not make the handler answer twice."""
import json
import unittest

from cozy.server import handler_for


class _Sock:
    def __init__(self, fail_at):
        self.fail_at = fail_at
        self.codes = []
        self.body = b""

    def send_response(self, code):
        self.codes.append(code)
        if self.fail_at == "response":
            raise ConnectionResetError(10054, "reset")

    def send_header(self, *_a):
        pass

    def end_headers(self):
        pass

    def write(self, b):
        if self.fail_at == "body":
            raise ConnectionAbortedError(10053, "aborted")
        self.body += b


class EngineDoor(unittest.TestCase):
    def _handler(self, fail_at):
        H = handler_for(object())
        h = H.__new__(H)
        sock = _Sock(fail_at)
        h.wfile = sock
        h.send_response = sock.send_response
        h.send_header = sock.send_header
        h.end_headers = sock.end_headers
        return h, sock

    def test_a_dropped_caller_is_not_answered_again(self):
        h, sock = self._handler("response")
        h._send(200, dict(ok=True, result=1))
        self.assertEqual(sock.codes, [200])
        h, sock = self._handler("body")
        h._send(200, dict(ok=False, error="x"))
        self.assertEqual(sock.codes, [200])
        self.assertEqual(sock.body, b"")

    def test_a_live_caller_gets_the_json(self):
        h, sock = self._handler(None)
        h._send(200, dict(ok=True, result=3))
        self.assertEqual(json.loads(sock.body), {"ok": True, "result": 3})
