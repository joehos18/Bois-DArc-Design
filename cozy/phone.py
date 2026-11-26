"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) A small, read-only Bois D'Arc Design viewer with note entry."""

import argparse
import html
import ipaddress
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

DEFAULT_UPDATES = (
    r"/path/to/shop-drive\1 Joes Folder\Our Cozy Shop"
    r"\Cozy CAD-CAM Plan\Build Updates"
)
READ_COMMANDS = frozenset(
    {"documents", "cut_list", "cam_runs", "tree", "notes", "parameters", "cam_tree"}
)
MAX_FORM_BYTES = 64 * 1024

CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body {
    margin: 0; background: #1e1f22; color: #e6e6e6;
    font: 17px/1.5 system-ui, sans-serif;
}
main { max-width: 720px; margin: auto; padding: 18px; }
a { color: #e8833a; }
h1 { font-size: 1.8rem; }
h2 { font-size: 1.3rem; }
.card {
    display: block; background: #292b30; border: 1px solid #45474d;
    border-radius: 12px; padding: 18px; margin: 16px 0;
    overflow-wrap: anywhere;
}
a.card { text-decoration: none; min-height: 64px; }
a.card strong { display: block; font-size: 1.2rem; }
.meta { color: #c4c5c8; }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; }
th, td {
    padding: 12px 8px; border-bottom: 1px solid #45474d;
    text-align: left; white-space: nowrap;
}
label { display: block; margin-top: 16px; margin-bottom: 6px; }
select, textarea, button {
    font: inherit; width: 100%; min-height: 48px;
    padding: 12px; border-radius: 8px; border: 1px solid #686a70;
}
select, textarea { background: #1e1f22; color: #e6e6e6; }
textarea { min-height: 140px; resize: vertical; }
button {
    margin-top: 16px; background: #e8833a; color: #171717;
    font-weight: bold; cursor: pointer;
}
a:focus-visible, button:focus-visible,
select:focus-visible, textarea:focus-visible {
    outline: 3px solid #e8833a; outline-offset: 4px;
}
.back { display: inline-block; padding: 12px 0; min-height: 48px; }
.status { display: inline-block; font-weight: bold; }
.status::before { content: "●"; margin-right: 8px; }
.pass { color: #83e5a0; }
.fail { color: #ff9292; }
.tag {
    display: inline-block; padding: 2px 8px; margin-left: 6px;
    border: 1px solid #777; border-radius: 6px; font-size: .85rem;
}
.note-text { white-space: pre-wrap; overflow-wrap: anywhere; }
li { margin: 8px 0; }
"""


def escape(value):
    return html.escape("" if value is None else str(value), quote=True)


def doc_url(name):
    return "/doc/" + quote(str(name), safe="")


def inline_markdown(text):
    """Escape first, then allow only paired **bold** markers."""
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escape(text))


def render_markdown(text):
    """Support headings, bullets and single-line paragraphs; no raw HTML."""
    output = []
    in_list = False
    for line in text.splitlines():
        if line.startswith("- "):
            if not in_list:
                output.append("<ul>")
                in_list = True
            output.append(f"<li>{inline_markdown(line[2:])}</li>")
            continue
        if in_list:
            output.append("</ul>")
            in_list = False
        if line.startswith("## "):
            output.append(f"<h3>{inline_markdown(line[3:])}</h3>")
        elif line.startswith("# "):
            output.append(f"<h2>{inline_markdown(line[2:])}</h2>")
        elif line.strip():
            output.append(f"<p>{inline_markdown(line)}</p>")
    if in_list:
        output.append("</ul>")
    return "\n".join(output)


def latest_update(updates_dir):
    try:
        files = [path for path in Path(updates_dir).glob("*.md") if path.is_file()]
        if not files:
            return "<p>No build updates yet.</p>"
        newest = max(files, key=lambda path: (path.stat().st_mtime_ns, path.name))
        contents = newest.read_text(encoding="utf-8-sig")
        return (
            f'<p class="meta">{escape(newest.name)}</p>'
            + render_markdown(contents)
        )
    except (OSError, UnicodeError):
        return "<p>Build updates are temporarily unavailable.</p>"


def page(title, contents):
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)} · Bois D'Arc Design</title>"
        f"<style>{CSS}</style></head><body><main>"
        f"{contents}</main></body></html>"
    )


def parts_in(node):
    """Walk nested assemblies and return their part instances."""
    if isinstance(node, list):
        for child in node:
            yield from parts_in(child)
    elif isinstance(node, dict):
        if node.get("kind") == "part":
            yield node
        for child in node.get("children") or []:
            yield from parts_in(child)


def lock_owner(lock):
    if not lock:
        return "unlocked"
    if isinstance(lock, dict):
        return lock.get("owner") or lock.get("caller") or str(lock)
    return lock


def home_page(client, updates_dir):
    contents = [
        "<h1>Bois D'Arc Design</h1>",
        '<section class="card"><h2>Latest build update</h2>',
        latest_update(updates_dir),
        "</section><h2>Documents</h2>",
    ]
    documents = client.documents()
    for document in documents:
        name = document.get("name", "")
        contents.append(
            f'<a class="card" href="{escape(doc_url(name))}">'
            f"<strong>{escape(name)}</strong>"
            f'<span class="meta">Version {escape(document.get("version"))}'
            f' · Lock owner: {escape(lock_owner(document.get("lock")))}</span>'
            "</a>"
        )
    if not documents:
        contents.append("<p>No documents available.</p>")
    return page("Bois D'Arc Design", "".join(contents))


def document_page(client, name):
    cut_list = client.cut_list(doc=name)
    runs = client.cam_runs(doc=name)
    parts = list(parts_in(client.tree(doc=name)))
    notes = client.notes(doc=name)

    contents = [
        '<a class="back" href="/">← All documents</a>',
        f"<h1>{escape(name)}</h1>",
        '<section class="card"><h2>Cut list</h2>',
        '<div class="table-wrap"><table><thead><tr>',
        "<th scope=\"col\">Part</th><th scope=\"col\">Qty</th>",
        "<th scope=\"col\">T</th><th scope=\"col\">W</th>",
        "<th scope=\"col\">L</th></tr></thead><tbody>",
    ]
    for row in cut_list:
        contents.append(
            "<tr>"
            + "".join(
                f"<td>{escape(row.get(key, ''))}</td>"
                for key in ("part", "qty", "T", "W", "L")
            )
            + "</tr>"
        )
    contents.append("</tbody></table></div>")
    if not cut_list:
        contents.append("<p>No cut list available.</p>")
    contents.append('</section><section class="card"><h2>CAM runs</h2>')
    for run in runs:
        passed = run.get("all_pass") is True
        status = "ALL PASS" if passed else "NOT PASS"
        status_class = "pass" if passed else "fail"
        contents.append(
            "<p>"
            f"<strong>{escape(run.get('run', ''))}</strong><br>"
            f'<span class="status {status_class}">{status}</span>'
            f" · {len(run.get('files') or [])} programs</p>"
        )
    if not runs:
        contents.append("<p>No CAM runs available.</p>")

    contents.append('</section><section class="card"><h2>CAM status lights</h2>')       # Rowan 10-17: the 3j workspace lights
    try:
        lights = client.cam_tree(doc=name)
        colours = {"green": "pass", "red": "fail"}
        for s in lights.get("setups", []):
            cls = colours.get(s.get("light"), "")
            word = {"green": "PASS", "red": "FAIL"}.get(s.get("light"), "WAITING")
            contents.append(f'<p><span class="status {cls}">{word}</span> {escape(s.get("label", ""))} '
                            f'<span class="meta">({escape(s.get("type", ""))})</span></p>')
    except Exception as exc:
        contents.append(f"<p class=\"meta\">No CAM workspace: {escape(exc)}</p>")
    contents.append('</section><section class="card"><h2>Parts</h2><ul>')
    for part in parts:
        tags = ""
        if part.get("side") == "LEFT":
            tags += '<span class="tag">LEFT</span>'
        if part.get("mirrored"):
            tags += '<span class="tag">mirror</span>'
        contents.append(f"<li>{escape(part.get('name', ''))}{tags}</li>")
    contents.append("</ul>")
    if not parts:
        contents.append("<p>No parts available.</p>")

    contents.append('</section><section class="card"><h2>Notes</h2>')
    for note in sorted(
        notes, key=lambda item: str(item.get("time") or ""), reverse=True
    ):
        contents.append(
            "<article>"
            f'<p class="meta">{escape(note.get("time", ""))}'
            f' · {escape(note.get("caller", ""))}'
            f' · {escape(note.get("part") or "whole design")}</p>'
            f'<p class="note-text">{escape(note.get("text", ""))}</p>'
            "</article>"
        )
    if not notes:
        contents.append("<p>No notes yet.</p>")

    contents.append(
        f'<form method="post" action="{escape(doc_url(name) + "/note")}">'
        '<label for="part">Part</label><select id="part" name="part">'
        '<option value="">whole design</option>'
    )
    names = dict.fromkeys(str(part.get("name", "")) for part in parts)
    for part_name in names:
        if part_name:
            contents.append(
                f'<option value="{escape(part_name)}">{escape(part_name)}</option>'
            )
    contents.append(
        '</select><label for="text">Note</label>'
        '<textarea id="text" name="text" required></textarea>'
        '<button type="submit">Leave note</button></form></section>'
    )
    return page(name, "".join(contents))


def make_server(bind_ip, port, client_factory, updates_dir):
    """Create an unstarted server. Binding restrictions belong to main()."""

    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, body, content_type, location=None):
            payload = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; "
                "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
            )
            if location is not None:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(payload)

        def send_json(self, status, value):
            self.respond(
                status,
                json.dumps(value, ensure_ascii=False),
                "application/json; charset=utf-8",
            )

        def send_html(self, status, body):
            self.respond(status, body, "text/html; charset=utf-8")

        def problem(self, status, message):
            self.send_html(
                status,
                page(
                    "Request failed",
                    f"<h1>Request failed</h1><p>{escape(message)}</p>"
                    '<a class="back" href="/">All documents</a>',
                ),
            )

        def do_GET(self):
            parsed = urlsplit(self.path)
            path = parsed.path

            if path.startswith("/api/"):
                command = path[len("/api/"):]
                if command not in READ_COMMANDS:
                    self.send_json(404, {"error": "Unknown read-only command"})
                    return
                query = parse_qs(parsed.query, keep_blank_values=True)
                arguments = {}
                if "doc" in query:
                    arguments["doc"] = query["doc"][0]
                try:
                    result = getattr(client_factory(), command)(**arguments)
                    self.send_json(200, result)
                except Exception as exc:
                    self.send_json(502, {"error": str(exc)})
                return

            try:
                if path == "/":
                    body = home_page(client_factory(), updates_dir)
                else:
                    segments = path.split("/")
                    if (
                        len(segments) != 3
                        or segments[1] != "doc"
                        or not segments[2]
                    ):
                        self.problem(404, "Page not found")
                        return
                    name = unquote(segments[2])
                    body = document_page(client_factory(), name)
                self.send_html(200, body)
            except Exception as exc:
                self.problem(502, str(exc))

        def do_POST(self):
            segments = urlsplit(self.path).path.split("/")
            if (
                len(segments) != 4
                or segments[1] != "doc"
                or not segments[2]
                or segments[3] != "note"
            ):
                self.send_json(404, {"error": "Route not found"})
                return

            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                self.problem(415, "Expected a form-encoded note")
                return
            if self.headers.get("Transfer-Encoding"):
                self.problem(400, "Transfer-Encoding is not supported")
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self.problem(400, "A valid Content-Length is required")
                return
            if length < 0 or length > MAX_FORM_BYTES:
                self.problem(413, "Note form is too large")
                return

            try:
                raw = self.rfile.read(length).decode("utf-8")
                fields = parse_qs(
                    raw, keep_blank_values=True, errors="strict", max_num_fields=10
                )
            except (UnicodeError, ValueError):
                self.problem(400, "Invalid note form")
                return
            text = fields.get("text", [""])[0]
            part = fields.get("part", [""])[0]
            if not text.strip():
                self.problem(400, "Please enter a note")
                return

            name = unquote(segments[2])
            try:
                client_factory().add_note(doc=name, text=text, part=part)
            except Exception as exc:
                self.problem(502, str(exc))
                return
            self.respond(
                303, "", "text/plain; charset=utf-8", location=doc_url(name)
            )

    return ThreadingHTTPServer((bind_ip, port), Handler)


def tailnet_bind(value):
    message = "bind must be a tailnet IPv4 address starting with '100.', or 127.0.0.1 behind 'tailscale serve' (tailnet-only HTTPS)"
    if value == "127.0.0.1":                     # Rowan 10-17: served through `tailscale serve` like Esme's page - no firewall prompt
        return value
    if not value or not value.startswith("100."):
        raise argparse.ArgumentTypeError(message)
    try:
        ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as exc:
        raise argparse.ArgumentTypeError(message) from exc
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True, type=tailnet_bind)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--updates", default=DEFAULT_UPDATES)
    args = parser.parse_args(argv)

    # Validate arguments before importing or starting the engine.
    import os
    import sys
    if sys.stderr is None or sys.stdout is None:          # pythonw (hidden): the request log would crash every request - Rowan 10-17
        log = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "projects", "phone.log"), "a", buffering=1)
        sys.stderr = sys.stdout = log
    from cozy.client import Client, ensure_engine

    ensure_engine()
    server = make_server(
        args.bind, args.port, lambda: Client("Joe"), args.updates
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
