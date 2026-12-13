"""Private stdin-controlled lifecycle for the Windows desktop launcher.

No control HTTP endpoint is exposed. The existing super-admin login/CSRF/Host
checks remain intact. Closing the parent pipe drains work, never kills jobs.
"""
from __future__ import annotations

import argparse
import socket
import sys
import threading
from typing import TextIO
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from werkzeug.serving import ThreadedWSGIServer

from lexbrief.admin import auth
from lexbrief.admin.panel import CSP, create_app
from lexbrief.config import Settings


class _LocalServer(ThreadedWSGIServer):
    # Windows SO_REUSEADDR can steal an occupied port. Exclusivity matters more
    # than hot reload for a desktop application that reuses an existing panel.
    allow_reuse_address = False
    daemon_threads = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def emit(output: TextIO, message: str) -> None:
    try:
        output.write(message.replace("\r", " ").replace("\n", " ") + "\n")
        output.flush()
    except (BrokenPipeError, OSError):
        # The parent may already be gone; cleanup must still complete.
        pass


def existing_panel(url: str) -> bool:
    """Recognize the existing local sign-in page; never follow redirects/proxies.

    This is accidental port-collision detection, not a security boundary against
    a hostile process already running as the same Windows user.
    """
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(Request(url + "healthz"), timeout=1) as response:
            if response.status != 200 or response.read(32) != b"ok":
                return False
        with opener.open(Request(url + "login"), timeout=1) as response:
            return (
                response.status == 200
                and response.headers.get("Content-Security-Policy") == CSP
                and "<title>Sign in · LexBrief Admin</title>"
                in response.read(65536).decode("utf-8", errors="replace")
            )
    except (HTTPError, URLError, OSError, ValueError):
        return False


def _wait_for_stop(control: TextIO) -> None:
    for line in control:
        if line.strip() == "STOP":
            break
    # EOF (including launcher crash) is also a graceful stop request.


def serve_desktop(
    settings: Settings, *, control: TextIO | None = None, output: TextIO | None = None
) -> int:
    control = sys.stdin if control is None else control
    output = sys.stdout if output is None else output
    if auth.load_credentials(settings) is None:
        emit(output, "SETUP_REQUIRED")
        return 2
    url = f"http://127.0.0.1:{settings.admin_port}/"
    if existing_panel(url):
        emit(output, "READY|" + url + "|external")
        _wait_for_stop(control)
        emit(output, "STOPPING")
        return 0

    app = create_app(settings)
    try:
        server = _LocalServer("127.0.0.1", settings.admin_port, app)
    except (OSError, SystemExit):
        # A second launcher may have won the bind race. Never stop its process.
        if existing_panel(url):
            emit(output, "READY|" + url + "|external")
            _wait_for_stop(control)
            emit(output, "STOPPING")
            return 0
        emit(output, "ERROR|The local port is unavailable. Close the conflicting application or check LEXBRIEF_ADMIN_PORT.")
        return 1

    # Wait for in-flight approve/reject requests before exiting, then wait for
    # the separately managed social jobs. The WSGI listener closes first so no
    # new panel work can arrive while shutdown is draining existing work.
    server.daemon_threads = False
    thread = threading.Thread(target=server.serve_forever, name="lexbrief-desktop-http")
    thread.start()
    try:
        emit(output, "READY|" + url + "|owned")
        _wait_for_stop(control)
    finally:
        emit(output, "STOPPING")
        server.shutdown()
        server.server_close()
        thread.join()
        jobs = app.extensions["lexbrief"]["jobs"]
        if jobs.active() is not None:
            emit(output, "BUSY")
        pause = threading.Event()
        while jobs.active() is not None:
            pause.wait(0.1)
    return 0


def setup_console() -> int:
    """Prompt only in a visible console; no credentials enter the GUI or logs."""
    from lexbrief.admin_cli import main as admin_main

    try:
        settings = Settings.from_env()
        if auth.credentials_path(settings).exists():
            print("An admin credential file already exists. It will not be replaced.")
            print("Use scripts\\admin.cmd reset-password if you need to recover access.")
            return 2
        print("LexBrief: create your one super-admin account on this PC.")
        print("Passwords stay in this console. TOTP is enabled; save its secret before closing.")
        identifier = input("Super-admin ID (1-64 characters, no spaces): ").strip()
        if not identifier or len(identifier) > 64 or any(ch.isspace() for ch in identifier):
            print("Invalid admin ID. No account was created.")
            return 2
        return admin_main(["setup", "--id", identifier])
    except (EOFError, KeyboardInterrupt):
        return 2
    finally:
        try:
            input("Press Enter to close this setup window...")
        except (EOFError, KeyboardInterrupt):
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local lifecycle helper for LexBrief.exe")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--serve", action="store_true")
    modes.add_argument("--setup", action="store_true")
    args = parser.parse_args(argv)
    if args.setup:
        return setup_console()
    try:
        return serve_desktop(Settings.from_env())
    except Exception as exc:
        emit(sys.stdout, "ERROR|" + str(exc))
        return 1
