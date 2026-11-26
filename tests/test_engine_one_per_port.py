"""ONE engine per port (10-19: SO_REUSEADDR on Windows let 402 engines start, 12 of them on 8765 at once). A second server on a port
that is already serving must fail to bind - the stale-engine restart then can never pile engines up."""
import socket
import threading
import unittest

from common import cleanup, temp_engine
from cozy import server


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class OnePerPort(unittest.TestCase):
    def test_a_second_engine_cannot_bind_the_same_port(self):
        eng, d = temp_engine()
        p = _free_port()
        a = server.serve(p, eng)
        t = threading.Thread(target=a.serve_forever, daemon=True)
        t.start()
        try:
            with self.assertRaises(OSError):
                server.serve(p, eng)
        finally:
            a.shutdown()
            a.server_close()
            cleanup(d)

    def test_the_port_is_free_again_after_a_stop(self):
        eng, d = temp_engine()
        p = _free_port()
        try:
            a = server.serve(p, eng)
            a.server_close()
            b = server.serve(p, eng)                            # a clean restart still works
            b.server_close()
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
