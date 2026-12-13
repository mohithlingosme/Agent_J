"""Desktop lifecycle integration tests, always against temporary data roots."""
from __future__ import annotations

import http.client
import io
import os
import queue
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from lexbrief.admin import auth, desktop
from lexbrief.config import Settings

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(monkeypatch, tmp_path):
    for key, value in {
        "LEXBRIEF_DATA_ROOT": tmp_path,
        "LEXBRIEF_DB_FILE": tmp_path / "test.db",
        "LEXBRIEF_ADMIN_ROOT": tmp_path / "admin",
        "LEXBRIEF_LOGS_ROOT": tmp_path / "logs",
        "LEXBRIEF_REPORTS_ROOT": tmp_path / "reports",
        "LEXBRIEF_SOCIAL_ROOT": tmp_path / "social",
        "LEXBRIEF_EXPORTS_ROOT": tmp_path / "exports",
        "LEXBRIEF_BACKUPS_ROOT": tmp_path / "backups",
        "LEXBRIEF_DEPLOY_MODE": "none",
    }.items():
        monkeypatch.setenv(key, str(value))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        monkeypatch.setenv("LEXBRIEF_ADMIN_PORT", str(sock.getsockname()[1]))
    return Settings.from_env()


def launch():
    process = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "desktop_app.py"), "--serve"],
        cwd=ROOT, env=os.environ.copy(), stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
    )
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line.strip()) for line in process.stdout], daemon=True).start()
    return process, lines


def stop(process):
    if process.poll() is None:
        process.stdin.close()  # EOF is the same graceful stop as a GUI exit.
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            # Only a subprocess created by this isolated test can be terminated.
            process.kill()
            process.wait(timeout=5)
            pytest.fail("desktop child did not stop after stdin EOF")


def request(port, path, *, host=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", path, headers={"Host": host} if host else {})
        response = connection.getresponse()
        return response.status, dict(response.headers), response.read()
    finally:
        connection.close()


def test_missing_admin_does_not_create_credentials_or_listener(settings):
    out = io.StringIO()
    assert desktop.serve_desktop(settings, control=io.StringIO("STOP\n"), output=out) == 2
    assert out.getvalue() == "SETUP_REQUIRED\n"
    assert not auth.credentials_path(settings).exists()
    assert not settings.database_file.exists()


def test_real_start_login_guards_attach_and_eof_shutdown(settings):
    auth.create_admin(settings, "desktop-test", "sandbox password only", totp_secret="")
    owner, lines = launch()
    attached = None
    try:
        url = f"http://127.0.0.1:{settings.admin_port}/"
        assert lines.get(timeout=20) == "READY|" + url + "|owned"
        assert request(settings.admin_port, "/healthz")[2] == b"ok"
        status, headers, _ = request(settings.admin_port, "/")
        assert status == 302 and headers["Location"] == "/login"
        status, headers, body = request(settings.admin_port, "/login")
        assert status == 200 and b"LexBrief admin" in body
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert request(settings.admin_port, "/healthz", host="attacker.example")[0] == 403
        attached, attached_lines = launch()
        assert attached_lines.get(timeout=20) == "READY|" + url + "|external"
        attached.stdin.write("STOP\n")
        attached.stdin.flush()
        assert attached.wait(timeout=10) == 0
        assert request(settings.admin_port, "/healthz")[0] == 200
    finally:
        if attached is not None:
            stop(attached)
        stop(owner)
    assert owner.returncode == 0
    with socket.socket() as sock:
        assert sock.connect_ex(("127.0.0.1", settings.admin_port)) != 0
    assert not list(settings.logs_root.rglob("*.lock"))


def test_foreign_port_is_not_attached_or_stopped(settings, monkeypatch):
    class Foreign(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")  # Generic health endpoint is insufficient.

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", settings.admin_port), Foreign)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    auth.create_admin(settings, "desktop-test", "sandbox password only", totp_secret="")
    try:
        out = io.StringIO()
        assert desktop.serve_desktop(settings, control=io.StringIO("STOP\n"), output=out) == 1
        assert out.getvalue().startswith("ERROR|")
        assert "READY|" not in out.getvalue()
        assert request(settings.admin_port, "/healthz")[0] == 200
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_owned_shutdown_drains_jobs_before_return(settings, monkeypatch):
    auth.create_admin(settings, "desktop-test", "sandbox password only", totp_secret="")
    order = []
    exited = threading.Event()

    class Server:
        def serve_forever(self):
            exited.wait()

        def shutdown(self):
            order.append("shutdown")
            exited.set()

        def server_close(self):
            order.append("drain-requests")

    class Jobs:
        checks = 0

        def active(self):
            order.append("check-job")
            self.checks += 1
            return object() if self.checks <= 2 else None

    class App:
        extensions = {"lexbrief": {"jobs": Jobs()}}

    monkeypatch.setattr(desktop, "existing_panel", lambda _: False)
    monkeypatch.setattr(desktop, "create_app", lambda _: App())
    monkeypatch.setattr(desktop, "_LocalServer", lambda *args, **kwargs: Server())
    out = io.StringIO()
    assert desktop.serve_desktop(settings, control=io.StringIO("STOP\n"), output=out) == 0
    assert order[:2] == ["shutdown", "drain-requests"]
    assert out.getvalue().splitlines()[-2:] == ["STOPPING", "BUSY"]
    assert len([item for item in order if item == "check-job"]) == 3


def test_setup_never_overwrites_existing_credentials(settings, monkeypatch):
    path = auth.credentials_path(settings)
    path.parent.mkdir(parents=True)
    path.write_text("even an unreadable existing file must be preserved", encoding="utf-8")
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert desktop.setup_console() == 2
    assert path.read_text(encoding="utf-8") == "even an unreadable existing file must be preserved"


def test_setup_requires_valid_user_id_before_calling_admin_cli(settings, monkeypatch):
    import lexbrief.admin_cli

    calls = []
    monkeypatch.setattr(lexbrief.admin_cli, "main", lambda args: calls.append(args) or 0)
    answers = iter(["bad id", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert desktop.setup_console() == 2
    assert not calls
    answers = iter(["my-editor", ""])
    assert desktop.setup_console() == 0
    assert calls == [["setup", "--id", "my-editor"]]
    assert not auth.credentials_path(settings).exists()  # CLI mocked; no real secret created.


def test_existing_probe_does_not_follow_redirects(settings):
    paths = []

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", settings.admin_port), Redirect)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        assert not desktop.existing_panel(f"http://127.0.0.1:{settings.admin_port}/")
        assert paths == ["/healthz"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
