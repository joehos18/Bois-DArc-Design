"""Tests use the supplied context JSON and only local loopback HTTP. (Drafted by GPT/Codex 10-17, reviewed by Rowan.)"""
import common  # noqa: F401  (puts cozycad on sys.path)

import copy
import http.client
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from urllib.parse import quote, urlencode

from cozy import phone


CONTEXT_DIR = Path(__file__).resolve().parent / "data" / "ctx"


class FakeClient:
    def __init__(self):
        self.data = {
            command: json.loads(
                (CONTEXT_DIR / f"{command}.json").read_text(encoding="utf-8")
            )
            for command in (
                "documents", "cut_list", "cam_runs", "tree", "parameters", "cam_tree"
            )
        }
        self.saved_notes = []
        self.add_note_calls = []
        self.read_calls = []

    def _read(self, command, arguments):
        self.read_calls.append((command, arguments))
        return copy.deepcopy(self.data[command])

    def documents(self, **arguments):
        return self._read("documents", arguments)

    def cut_list(self, **arguments):
        return self._read("cut_list", arguments)

    def cam_runs(self, **arguments):
        return self._read("cam_runs", arguments)

    def tree(self, **arguments):
        return self._read("tree", arguments)

    def cam_tree(self, **arguments):
        return self._read("cam_tree", arguments)

    def parameters(self, **arguments):
        return self._read("parameters", arguments)

    def notes(self, **arguments):
        self.read_calls.append(("notes", arguments))
        return copy.deepcopy(self.saved_notes)

    def add_note(self, *, doc, text, part=""):
        self.add_note_calls.append({"doc": doc, "text": text, "part": part})
        note = {
            "time": "2026-10-17T12:00:00",
            "caller": "Joe",
            "part": part,
            "text": text,
        }
        self.saved_notes.append(note)
        return copy.deepcopy(note)


class PhoneTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.updates = Path(temporary.name)
        self.server = phone.make_server(
            "127.0.0.1", 0, lambda: self.client, self.updates
        )
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive())

    def request(self, method, path, fields=None):
        connection = http.client.HTTPConnection(
            *self.server.server_address, timeout=5
        )
        headers = {}
        body = None
        if fields is not None:
            body = urlencode(fields).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return (
                response.status,
                dict(response.getheaders()),
                response.read().decode("utf-8"),
            )
        finally:
            connection.close()

    def test_home_lists_documents(self):
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("Dresser Door", body)
        self.assertIn('href="/doc/Dresser%20Door"', body)
        self.assertIn("Version 1", body)
        self.assertIn("unlocked", body)
        self.assertIn("Latest build update", body)

    def test_document_details_and_cam_light(self):
        status, _, body = self.request("GET", "/doc/Dresser%20Door")
        self.assertEqual(status, 200)
        self.assertIn("Door stile", body)
        self.assertIn('<span class="status pass">ALL PASS</span>', body)
        self.assertIn("10 programs", body)
        self.assertIn('<span class="tag">LEFT</span>', body)
        self.assertIn('<span class="tag">mirror</span>', body)
        self.assertIn('<option value="">whole design</option>', body)
        self.assertIn('<option value="stile_L">stile_L</option>', body)
        self.assertIn("Leave note", body)

    def test_failed_cam_light(self):
        self.client.data["cam_runs"][0]["all_pass"] = False
        _, _, body = self.request("GET", "/doc/Dresser%20Door")
        self.assertIn('<span class="status fail">NOT PASS</span>', body)

    def test_post_note_and_redirect(self):
        status, headers, _ = self.request(
            "POST",
            "/doc/Dresser%20Door/note",
            {"text": "Check the left stile.", "part": "stile_L"},
        )
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/doc/Dresser%20Door")
        self.assertEqual(
            self.client.add_note_calls,
            [{
                "doc": "Dresser Door",
                "text": "Check the left stile.",
                "part": "stile_L",
            }],
        )

    def test_note_script_is_escaped(self):
        text = '<script>alert("hello")</script>'
        status, _, _ = self.request(
            "POST", "/doc/Dresser%20Door/note", {"text": text, "part": ""}
        )
        self.assertEqual(status, 303)
        _, _, body = self.request("GET", "/doc/Dresser%20Door")
        self.assertNotIn("<script>", body)
        self.assertIn(
            "&lt;script&gt;alert(&quot;hello&quot;)&lt;/script&gt;", body
        )

    def test_notes_newest_first(self):
        self.client.saved_notes = [
            {
                "time": "2026-10-16T12:00:00",
                "caller": "Joe",
                "part": "",
                "text": "Earlier note",
            },
            {
                "time": "2026-10-17T12:00:00",
                "caller": "Joe",
                "part": "panel",
                "text": "Later note",
            },
        ]
        _, _, body = self.request("GET", "/doc/Dresser%20Door")
        self.assertLess(body.index("Later note"), body.index("Earlier note"))

    def test_api_tree(self):
        status, headers, body = self.request(
            "GET", "/api/tree?doc=Dresser%20Door"
        )
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        self.assertEqual(json.loads(body), self.client.data["tree"])
        self.assertEqual(
            self.client.read_calls, [("tree", {"doc": "Dresser Door"})]
        )

    def test_all_read_commands(self):
        for command in phone.READ_COMMANDS:
            with self.subTest(command=command):
                query = "" if command == "documents" else "?doc=Dresser%20Door"
                status, _, body = self.request("GET", f"/api/{command}{query}")
                self.assertEqual(status, 200)
                expected = (
                    self.client.saved_notes
                    if command == "notes"
                    else self.client.data[command]
                )
                self.assertEqual(json.loads(body), expected)

    def test_api_rejects_mutations(self):
        for command in ("publish_run", "add_note", "set_parameter", "call"):
            with self.subTest(command=command):
                status, headers, body = self.request("GET", f"/api/{command}")
                self.assertEqual(status, 404)
                self.assertIn("application/json", headers["Content-Type"])
                self.assertIn("error", json.loads(body))
        self.assertEqual(self.client.read_calls, [])
        self.assertEqual(self.client.add_note_calls, [])

    def test_latest_update_markdown_is_safe(self):
        older = self.updates / "older.md"
        newer = self.updates / "newer.md"
        older.write_text("Old update only", encoding="utf-8")
        newer.write_text(
            "# Progress\n## Assembly\n- **Ready** <script>bad()</script>\n",
            encoding="utf-8",
        )
        os.utime(older, (100, 100))
        os.utime(newer, (200, 200))

        _, _, body = self.request("GET", "/")
        self.assertIn("<h2>Progress</h2>", body)
        self.assertIn("<h3>Assembly</h3>", body)
        self.assertIn("<li><strong>Ready</strong>", body)
        self.assertIn("&lt;script&gt;bad()&lt;/script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertNotIn("Old update only", body)

    def test_engine_strings_are_escaped_and_names_url_quoted(self):
        name = 'Door / <test> "A"'
        self.client.data["documents"][0].update(
            name=name, lock={"owner": "<owner>"}
        )
        _, _, body = self.request("GET", "/")
        self.assertIn('href="/doc/' + quote(name, safe="") + '"', body)
        self.assertIn("Door / &lt;test&gt; &quot;A&quot;", body)
        self.assertIn("&lt;owner&gt;", body)

        self.client.data["cut_list"][0]["part"] = "<unsafe part>"
        _, _, body = self.request("GET", "/doc/" + quote(name, safe=""))
        self.assertIn("&lt;unsafe part&gt;", body)
        self.assertNotIn("<unsafe part>", body)
        self.assertIn(("tree", {"doc": name}), self.client.read_calls)

    def test_blank_note_is_not_saved(self):
        status, _, _ = self.request(
            "POST", "/doc/Dresser%20Door/note", {"text": "  ", "part": ""}
        )
        self.assertEqual(status, 400)
        self.assertEqual(self.client.add_note_calls, [])


class MainBindTests(unittest.TestCase):
    def test_refuses_non_tailnet_or_invalid_binds(self):
        for bind in ("0.0.0.0", "192.0.2.10", "", "100.invalid"):
            with self.subTest(bind=bind):
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as raised:
                        phone.main(["--bind", bind])
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("tailnet IPv4", stderr.getvalue())

    def test_bind_is_required(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                phone.main([])
        self.assertEqual(raised.exception.code, 2)

    def test_accepts_tailnet_address(self):
        self.assertEqual(phone.tailnet_bind("198.51.100.10"), "198.51.100.10")


if __name__ == "__main__":
    unittest.main()
