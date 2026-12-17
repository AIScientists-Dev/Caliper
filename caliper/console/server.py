"""Local web server for the console. Standard library only; binds to 127.0.0.1.

Endpoints
  GET  /                    the single-page console
  GET  /api/state?hours=H   lanes, stream, review queue, dial readout
  GET  /factory              a 3D picture of the dial (demo data, three.js bundled locally)
  GET  /api/bench            latest benchmark summary per domain (from `caliper bench`)
  POST /api/label           {"id", "correct": true|false}
  POST /api/job_label      {"id": job id, "correct": true|false}   ("Looks good" / "Not right")
  POST /api/seen           {"ids": [job ids]}                     marks finished jobs as read
  POST /api/dial            {"budget": 0.10}   share of jobs that may bring you in
  POST /api/ask_label       {"id", "auto_ok": true|false}  could Caliper have answered this question?
  POST /api/auto_answer     {"session"} -> {"answer": ...} or {}   (hands-free hook; off by default)
  POST /api/ui              {settings patch}         -> persisted to ui.json
  POST /api/intent          {"text": "只看红色的"}    -> {"patch", "chips", "source"}

Requests must carry a loopback Host header, and POSTs a matching Origin, so other
web pages open in the browser cannot read or drive the console.
"""
from __future__ import annotations

import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .engine import Console
from .intent import describe, parse_with_fallback

STATIC = os.path.join(os.path.dirname(__file__), "static")
_TYPES = {".html": "text/html; charset=utf-8", ".woff2": "font/woff2", ".svg": "image/svg+xml",
          ".js": "text/javascript", ".css": "text/css"}
_LOOPBACK = ("127.0.0.1", "localhost", "[::1]")


def _bench_home() -> str:
    return os.path.expanduser(os.environ.get("CALIPER_HOME") or "~/.caliper") + "/bench"


def bench_summaries() -> list:
    """Latest public benchmark result per domain, plus the domains still to come."""
    rows = []
    try:
        with open(os.path.join(_bench_home(), "omninvent", "latest.json")) as f:
            s = json.load(f)["summary"]
        rows.append({"label": "Hardware design (Omninvent)", "status": "measured", "date": s["date"],
                     "items": s["items"], "held": s["held"], "settings": s["settings"],
                     "pass_at_5": s["pass_at_5"], "wrong_at_5": s["wrong_at_5"],
                     "sentence": s["sentence"], "report": "/bench/omninvent.html"})
    except (OSError, ValueError, KeyError):
        rows.append({"label": "Hardware design (Omninvent)", "status": "not_run",
                     "note": "Run `caliper bench omninvent` to measure it on this machine."})
    rows.append({"label": "Biostatistics", "status": "planned",
                 "note": "Private for now; needs a local model run."})
    rows.append({"label": "Genomics RNA-seq", "status": "planned", "note": "Planned."})
    return rows


def free_port(start: int = 8765, tries: int = 50) -> int:
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("no free port")


def make_handler(console: Console, demo: bool = False):
    llm = None
    scorer = console.scorer
    if hasattr(scorer, "alive") and hasattr(scorer, "complete"):
        def llm(prompt: str) -> str:   # noqa: E306 - only used if the endpoint answers
            if not scorer.alive():
                raise RuntimeError("no local model")
            return scorer.complete(prompt, max_tokens=120)

    class Handler(BaseHTTPRequestHandler):
        server_version = "CaliperConsole/0.1"

        def log_message(self, fmt, *args):   # quiet: no request logs with paths/queries
            return

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in _LOOPBACK

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin:
                return True     # same-origin fetches from older browsers / curl
            o = urlparse(origin)
            return o.hostname in ("127.0.0.1", "localhost", "::1")

        def _send(self, code: int, body, ctype: str = "application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "loopback only"})
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._static("console.html")
            if u.path == "/factory":
                return self._static("factory.html")
            if u.path.startswith("/fonts/") or u.path.startswith("/vendor/") or u.path == "/favicon.svg":
                return self._static(u.path.lstrip("/"))
            if u.path == "/api/state":
                q = parse_qs(u.query)
                try:
                    hours = float(q.get("hours", ["0"])[0]) or console.ui()["window_hours"]
                except ValueError:
                    hours = console.ui()["window_hours"]
                st = console.state(hours=min(48.0, max(0.1, hours)))
                st["ui"] = console.ui()
                st["demo"] = demo
                return self._send(200, st)
            if u.path == "/api/lessons/diff":
                q = parse_qs(u.query)
                proj = q.get("project", [""])[0]
                cwd = next((m.get("cwd") for m in console.lane_meta.values() if m.get("project") == proj), "")
                return self._send(200, {"diff": console.lessons_diff(proj, cwd) if cwd else ""})
            if u.path == "/api/bench":
                return self._send(200, bench_summaries())
            if u.path == "/bench/omninvent.html":
                path = os.path.join(_bench_home(), "omninvent", "report.html")
                if os.path.isfile(path):
                    with open(path, "rb") as f:
                        return self._send(200, f.read(), "text/html; charset=utf-8")
            return self._send(404, {"error": "not found"})

        def _static(self, rel: str):
            path = os.path.realpath(os.path.join(STATIC, rel))
            if not path.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(path):
                return self._send(404, {"error": "not found"})
            with open(path, "rb") as f:
                data = f.read()
            self._send(200, data, _TYPES.get(os.path.splitext(path)[1], "application/octet-stream"))

        def do_POST(self):
            if not (self._host_ok() and self._origin_ok()):
                return self._send(403, {"error": "loopback only"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
            except ValueError:
                return self._send(400, {"error": "bad json"})
            path = urlparse(self.path).path
            try:
                if path == "/api/label":
                    rec = console.label(str(body["id"]), bool(body["correct"]))
                    return self._send(200, {"ok": True, "audit": rec["audit"]})
                if path == "/api/job_label":
                    rec = console.label_job(str(body["id"]), bool(body["correct"]))
                    console.mark_seen([str(body["id"])])
                    return self._send(200, {"ok": True})
                if path == "/api/ask_label":
                    console.label_ask(str(body["id"]), bool(body["auto_ok"]))
                    return self._send(200, {"ok": True})
                if path == "/api/auto_answer":
                    return self._send(200, console.auto_answer(str(body.get("session", ""))))
                if path == "/api/seen":
                    ids = body.get("ids") or []
                    console.mark_seen([str(i) for i in ids if isinstance(i, str)])
                    return self._send(200, {"ok": True})
                if path == "/api/dial":
                    console.set_budget(float(body.get("budget", body.get("alpha"))))
                    return self._send(200, {"ok": True})
                if path == "/api/ui":
                    return self._send(200, console.set_ui(body))
                if path == "/api/intent":
                    res = parse_with_fallback(str(body.get("text", ""))[:300], console.ui(), llm)
                    return self._send(200, dict(res, chips=describe(res["patch"])))
            except KeyError:
                return self._send(404, {"error": "unknown step"})
            except (TypeError, ValueError) as e:
                return self._send(400, {"error": str(e)})
            return self._send(404, {"error": "not found"})

    return Handler


def serve(console: Console, port: int = 0, demo: bool = False):
    port = port or free_port()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(console, demo))
    httpd.daemon_threads = True
    return httpd, port


def run_in_thread(console: Console, port: int = 0, demo: bool = False):
    httpd, port = serve(console, port, demo)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port
