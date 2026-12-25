"""Loopback-only ScholarRSI application. No build step or network listener on the LAN."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import secrets
import tempfile
import threading
import webbrowser

from scholar_rsi.application.workbench import Workbench
from scholar_rsi.services.runtime import P2Runtime
from scholar_rsi.storage.manuscript_repository import ConcurrentManuscriptUpdate

ROOT = Path(__file__).resolve().parents[3]
WEB = Path(__file__).with_name("web")
DESIGN = ROOT / "design" / "scholarrsi-v4"
ASSETS = {
    "/" + name: directory / name
    for directory, files in (
        (DESIGN, ("style.css", "icons.js", "ui.js")),
        (WEB, ("workspace.js", "evolution.js", "events.js", "live.css")),
    )
    for name in files
}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = False
    request_queue_size = 20

    def __init__(self, workspace, port=0):
        self.workspace = workspace
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.url = "http://" + self.host


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_content(self, text, mime="application/json", code=200):
        raw = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'; object-src 'none'",
        )
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.send_error(403)
        if self.path == "/":
            text = (WEB / "index.html").read_text(encoding="utf8")
            return self.send_content(text.replace("@TOKEN@", self.server.token), "text/html")
        if self.path in ASSETS:
            mime = "text/css" if self.path.endswith(".css") else "text/javascript"
            return self.send_content(ASSETS[self.path].read_text(encoding="utf8"), mime)
        self.send_error(404)

    def do_POST(self):
        server = self.server
        if (
            self.path != "/api"
            or self.headers.get("Host") != server.host
            or self.headers.get("Origin") != server.url
            or not secrets.compare_digest(
                self.headers.get("X-Workspace", "").encode(), server.token.encode()
            )
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > 40 * 1024**2:
                raise ValueError("请求为空或文件过大，请使用 28 MB 以内的文件")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict) or not isinstance(data.get("args"), dict):
                raise ValueError("请求格式无效")
            if data["action"] == "invoke":
                result = server.workspace.invoke(data["args"])
            else:
                with server.lock:
                    result = server.workspace.dispatch(data["action"], data["args"])
            raw = json.dumps({"result": result}, ensure_ascii=False)
        except (ValueError, KeyError, RuntimeError, ConcurrentManuscriptUpdate) as exc:
            return self.send_content(json.dumps({"error": str(exc)}, ensure_ascii=False), code=400)
        except Exception:
            logging.exception("Workbench request failed")
            return self.send_content(json.dumps({"error": "操作未完成，请检查本地服务日志"}), code=500)
        self.send_content(raw)


def run():
    parser = argparse.ArgumentParser(description="ScholarRSI 个人科研工作台")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--temporary", action="store_true", help="临时空库，退出后清除")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())) if args.temporary else ROOT
        rt = P2Runtime.from_project_root(root)
        stack.callback(rt.shutdown)
        app = Workbench(rt, ROOT)
        with LocalServer(app, args.port) as server:
            print(server.url, flush=True)
            print("临时空库" if args.temporary else f"资料库 {rt.database.path}", flush=True)
            if not args.no_browser:
                webbrowser.open(server.url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
