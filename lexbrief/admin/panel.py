"""The localhost-only LexBrief admin panel.

Security posture:

* binds only to 127.0.0.1 (``serve``) and refuses other client addresses or
  non-local ``Host`` headers (DNS-rebinding guard);
* one super-admin id, PBKDF2 password hash, optional TOTP with a one-step replay
  record, lockout after five failures, 30-minute idle / 8-hour absolute server-side
  sessions;
* every POST needs a per-session CSRF token, every form is same-origin;
* a restrictive Content-Security-Policy and no external assets;
* the credential files it writes are tightened to this account by
  :mod:`lexbrief.privatefile`, and their access state is printed by ``admin status``.

Actions that touch publishing or model-backed social generation only run from an
explicit POST after login. Approval runs the deploy command; rejection deletes
the brief and its exported and social files.
"""

from __future__ import annotations

import atexit
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from flask import (
    Flask,
    Response,
    abort,
    g,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from lexbrief.actionlog import append_action, read_actions
from lexbrief.admin import auth
from lexbrief.admin.jobs import JobBusy, JobManager
from lexbrief.analytics import learning
from lexbrief.analytics import reports as analytics_reports
from lexbrief.analytics import searchconsole
from lexbrief.analytics import sources as source_health
from lexbrief.analytics import store as analytics_store
from lexbrief.content import lifecycle
from lexbrief.content.items import ContentError, ContentStore
from lexbrief.creative import library as media_library
from lexbrief.creative import render as media_render
from lexbrief.jobs import JobStore
from lexbrief.backup import backup_database, backup_if_stale, last_backup
from lexbrief.config import Settings
from lexbrief.distribute import controls, credentials, packages, ship
from lexbrief.distribute import store as ledger_store
from lexbrief.evidence.ledger import (
    CLAIM_STATUSES,
    OWNER_PREFIX,
    STATUS_VERIFIED,
    WEAK_STATUSES,
    EvidenceError,
    EvidenceLedger,
)
from lexbrief.evidence.report import (
    build_report,
    latest_report,
    render_markdown,
    report_for_brief,
    report_for_item,
)
from lexbrief.locks import is_stale, read_holder
from lexbrief import notifications
from lexbrief import policy
from lexbrief import restore
from lexbrief.publishing import PublishError, approve_brief, reject_brief
from lexbrief.providers import ProviderRegistry
from lexbrief.providers import catalogue as provider_catalogue
from lexbrief.providers import checks as provider_checks
from lexbrief.seo import studio as seo_studio
from lexbrief.social import instagram, youtube
from lexbrief.social.common import SocialError
from lexbrief.storage.repo import Repository, connect, utc_now
from lexbrief.sysinfo import system_memory
from lexbrief.video import storyboard as video_storyboard
from lexbrief.video import studio as video_studio
from lexbrief.video import tools as video_tools

SESSION_COOKIE = "lexbrief_admin_session"
LOGIN_CSRF_COOKIE = "lexbrief_login_csrf"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; connect-src 'self'; font-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)
PUBLIC_ENDPOINTS = {"login", "static", "healthz"}
#: The flash classes the stylesheet defines. ``?level=`` arrives from a URL the owner can
#: edit, and Jinja escaping keeps it out of markup but not out of the class attribute --
#: so an unknown word is dropped rather than rendered.
FLASH_LEVELS = {"ok", "warn", "error"}
FLASH_MESSAGE_LIMIT = 400
#: How many profile diffs the analytics page reads at once. Twenty is the default
#: ``analytics.cmd diffs --limit`` already prints, so the queue on the page and the queue at a
#: console are the same twenty rows rather than two different windows onto the ledger.
ANALYTICS_DIFF_ROWS = 20
#: The two screens that carry the recovery card, as ``url_for`` endpoints, keyed by the value their own
#: hidden ``page`` field posts. A press goes back where it was pressed, and it can only go back here:
#: the redirect target is an allowlist lookup with a default, never a destination read off the request.
#: Both entries map a name to itself because the names are the endpoints -- the point of the table is
#: that an unknown word lands on the dashboard rather than on whatever a hand in the URL bar typed.
RESTORE_PAGES = {"dashboard": "dashboard", "studio": "studio"}


def flash_level(value: Any) -> str:
    """One level the stylesheet knows, defaulting to ``ok``."""
    name = str(value or "").strip().lower()
    return name if name in FLASH_LEVELS else "ok"


def flash_message(value: Any) -> str:
    """A message to show, cut to a length a page can still render.

    Every internal caller already passes a sentence; the limit is for the query string,
    which is the only one of these two that a URL decides.
    """
    return str(value or "")[:FLASH_MESSAGE_LIMIT]


def create_app(settings: Settings | None = None) -> Flask:
    settings = settings or Settings.from_env()
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        MAX_CONTENT_LENGTH=512 * 1024,
        TRUSTED_HOSTS=None,
    )
    store = auth.SessionStore()
    job_store: JobStore | None = None
    job_connection = None
    try:
        # A separate long-lived connection: job threads outlive any request, and
        # WAL lets them share the database with the per-request repository.
        job_connection = connect(settings.database_file, shared=True)
        job_store = JobStore(job_connection)
    except Exception:
        job_store = None
    if job_connection is not None:
        atexit.register(job_connection.close)
    jobs = JobManager(job_store)
    app.extensions["lexbrief"] = {
        "settings": settings,
        "sessions": store,
        "jobs": jobs,
        "job_store": job_store,
        "job_connection": job_connection,
    }

    # -- guards ---------------------------------------------------------

    @app.before_request
    def guard() -> Response | None:
        if request.remote_addr not in {"127.0.0.1", "::1"}:
            abort(403, "LexBrief admin is localhost-only")
        host = (request.host or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in ALLOWED_HOSTS:
            abort(403, "unexpected Host header")
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        session = store.get(
            request.cookies.get(SESSION_COOKIE), request.remote_addr or ""
        )
        g.session = session
        if session is None:
            return redirect(url_for("login"))
        if request.method == "POST":
            token = request.form.get("csrf") or request.headers.get("X-CSRF-Token")
            if not auth.csrf_matches(session.csrf, token):
                abort(400, "CSRF token missing or invalid")
        return None

    @app.after_request
    def secure_headers(response: Response) -> Response:
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.teardown_appcontext
    def close_repo(_exc: BaseException | None) -> None:
        repo = g.pop("repo", None)
        if repo is not None:
            try:
                repo.conn.close()
            except Exception:
                pass

    def repo() -> Repository:
        if "repo" not in g:
            g.repo = Repository(connect(settings.database_file))
        return g.repo

    # -- helpers --------------------------------------------------------

    def flash_url(endpoint: str, message: str, level: str = "ok", **values: Any) -> str:
        base = url_for(endpoint, **values)
        separator = "&" if "?" in base else "?"
        # A refusal can carry a whole traceback, and a redirect whose query a browser
        # truncates mid-percent-escape arrives as mojibake. The sentence is cut here,
        # where the cut is visible, rather than in transit.
        return (
            f"{base}{separator}msg={quote(flash_message(message))}"
            f"&level={quote(flash_level(level))}"
        )

    def page_context(title: str, section: str, **extra: Any) -> dict[str, Any]:
        context: dict[str, Any] = {
            "title": title,
            "section": section,
            "admin_id": g.session.admin_id if getattr(g, "session", None) else "",
            "csrf": g.session.csrf if getattr(g, "session", None) else "",
            "message": flash_message(request.args.get("msg", "")),
            "level": flash_level(request.args.get("level", "ok")),
            "deploy_mode": settings.deploy_mode,
            "active_job": jobs.active(),
            "pending_count": repo().pending_publication_count(),
            # Every page carries the publishing state, not just the Channels page: the pause is the one
            # fact that changes what an owner's next press means, and a nav badge is only honest if the
            # header knows it on every route. ``_distribution_summary`` returns None rather than raising.
            "distribution": _distribution_summary(repo().conn),
        }
        context.update(extra)
        return context

    def refresh_notification() -> None:
        # Keep data/notifications/pending.txt honest after approve/reject.
        try:
            notifications.write_pending_notification(settings, repo())
        except Exception:
            pass

    def open_folder(
        path: Any,
        endpoint: str,
        *,
        action: str = "",
        audit: dict[str, Any] | None = None,
        **values: Any,
    ) -> Response:
        """Show one folder to the owner and say in the audit trail which folder the press named.

        Handing ``action`` to this helper rather than logging in the route is a truthfulness choice, not
        tidiness: only here does anyone know whether Explorer actually got the folder, so a route that
        logged ``opened`` on entry would be recording a window that never appeared for a pack somebody
        had cleaned up. The three answers this helper can give therefore get three statuses — ``opened``,
        ``open-refused`` for a folder that is not there, ``open-failed`` for one Explorer rejected — and
        ``**values`` remain the flash's query parameters, so the page an owner lands on is untouched by an
        audit field. (#69g: the route audit asked which person pressed each of the panel's four Explorer
        controls, and only :func:`studio_media_open` had an answer.)
        """
        target = Path(str(path)).resolve()

        def record(status: str) -> None:
            if action:
                log(action, status=status, detail=str(target), **(audit or {}))

        if not target.is_dir():
            record("open-refused")
            return redirect(
                flash_url(endpoint, f"Folder not found: {target}", "error", **values)
            )
        if sys.platform == "win32" and hasattr(os, "startfile"):
            try:
                os.startfile(str(target))  # type: ignore[attr-defined]
            except OSError as exc:
                record("open-failed")
                return redirect(
                    flash_url(
                        endpoint, f"Could not open {target}: {exc}", "warn", **values
                    )
                )
            record("opened")
            return redirect(flash_url(endpoint, f"Opened {target.name} in Explorer.", **values))
        record("opened")
        return redirect(flash_url(endpoint, f"Ready folder: {target}", **values))

    def key_points(row: dict[str, Any]) -> list[str]:
        raw = row.get("key_points_json") or "[]"
        if isinstance(raw, list):
            return [str(item) for item in raw][:8]
        try:
            payload = json.loads(str(raw))
        except ValueError:
            return []
        return [str(item) for item in payload if str(item).strip()][:8] if isinstance(payload, list) else []

    def brief_view(row: dict[str, Any]) -> dict[str, Any]:
        view = dict(row)
        view["sources"] = repo().brief_sources(str(row["event_id"]))
        view["key_points"] = key_points(view)
        view["paragraphs"] = [
            part.strip()
            for part in str(view.get("body") or "").split("\n\n")
            if part.strip()
        ]
        # Read back, never recomputed: the page lists up to a hundred briefs and a full
        # identifier check on each would turn a page load into a batch job. ``approve`` builds a
        # fresh report whatever this says.
        view["verification"] = latest_report(repo().conn, brief_id=str(row["brief_id"]))
        return view

    def job_runner(fn: Any) -> Any:
        def run(job: Any) -> Any:
            connection = connect(settings.database_file)
            try:
                return fn(Repository(connection), job)
            finally:
                connection.close()

        return run

    def start_job(kind: str, title: str, fn: Any, fallback: str = "dashboard") -> Response:
        try:
            job = jobs.submit(kind, title, job_runner(fn))
        except JobBusy as exc:
            return redirect(flash_url(fallback, str(exc), "error"))
        return redirect(url_for("job_detail", job_id=job.id))

    def log(action: str, *, status: str = "", detail: str = "", **extra: Any) -> None:
        append_action(
            settings,
            action,
            actor=g.session.admin_id,
            status=status,
            detail=detail,
            remote_addr=request.remote_addr or "",
            **extra,
        )

    # -- authentication ------------------------------------------------

    @app.route("/healthz")
    def healthz() -> Response:
        # Liveness stays the plain word ``ok``: existing probes compare the body exactly. The
        # health-state summary rides along as additive headers so the probe can stay cheap and
        # never signs anyone in. The database is opened read-only and only when the file already
        # exists, so a probe never creates a file or a sidecar.
        response = Response("ok", mimetype="text/plain")
        try:
            from lexbrief import observability as _observability

            target = Path(settings.database_file)
            if target.is_file():
                has_wal = Path(str(target) + "-wal").exists()
                query = "mode=ro" if has_wal else "mode=ro&immutable=1"
                connection = sqlite3.connect(
                    target.resolve().as_uri() + "?" + query, uri=True, timeout=2.0
                )
                try:
                    connection.row_factory = sqlite3.Row
                    snapshot = _observability.health_snapshot(connection, settings)
                finally:
                    connection.close()
                response.headers["X-LexBrief-Health"] = str(snapshot.get("status") or "unknown")
                response.headers["X-LexBrief-Alerts"] = str(len(snapshot.get("alerts") or []))
        except Exception:  # noqa: BLE001 - the liveness answer must not depend on the summary
            response.headers["X-LexBrief-Health"] = "unknown"
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login() -> Response | str:
        if (
            request.method == "GET"
            and auth.load_credentials(settings) is not None
            and store.get(request.cookies.get(SESSION_COOKIE), request.remote_addr or "")
        ):
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE)
            form_token = request.form.get("csrf")
            if not auth.csrf_matches(cookie_token or "", form_token):
                # Never authenticate a stale/mismatched submission. Return a new
                # usable form instead of stranding the owner on a bare 400 page.
                response = make_login_response(
                    "Your sign-in form has been refreshed. Enter your details again "
                    "and use a current authenticator code. If this repeats, allow "
                    "cookies for 127.0.0.1 and close other LexBrief login tabs.",
                    "error",
                )
                response.status_code = 400
                return response
            admin_id = request.form.get("admin_id", "")
            password = request.form.get("password", "")
            code = request.form.get("totp", "")
            try:
                authenticated = auth.authenticate(settings, admin_id, password, code)
            except auth.ReplayedCode as exc:
                # Not a wrong answer: the password and the code were both right, and the
                # code had already opened this door. Saying so keeps the owner away from
                # the one remedy that would really damage the account.
                append_action(
                    settings,
                    "login",
                    actor=admin_id.strip()[:64],
                    status="replayed",
                    detail=str(exc),
                    remote_addr=request.remote_addr or "",
                )
                return make_login_response(str(exc), "error")
            except auth.LockedOut as exc:
                append_action(
                    settings,
                    "login",
                    actor=admin_id.strip()[:64],
                    status="locked",
                    detail=str(exc),
                    remote_addr=request.remote_addr or "",
                )
                response = make_login_response(str(exc), "error")
                return response
            except auth.AuthError as exc:
                append_action(
                    settings,
                    "login",
                    actor=admin_id.strip()[:64],
                    status="failed",
                    detail=str(exc),
                    remote_addr=request.remote_addr or "",
                )
                return make_login_response("Invalid credentials", "error")
            session = store.create(authenticated, request.remote_addr or "")
            append_action(
                settings,
                "login",
                actor=authenticated,
                status="ok",
                remote_addr=request.remote_addr or "",
            )
            response = redirect(url_for("dashboard"))
            response.set_cookie(
                SESSION_COOKIE,
                session.token,
                httponly=True,
                samesite="Strict",
                max_age=auth.SESSION_MAX_SECONDS,
                path="/",
            )
            response.delete_cookie(LOGIN_CSRF_COOKIE, path="/")
            return response

        return make_login_response(
            flash_message(request.args.get("msg", "")),
            flash_level(request.args.get("level", "ok")),
        )

    def make_login_response(message: str, level: str) -> Response:
        # Do not rotate a browser's token for every tab, refresh or failed
        # password. That invalidates forms already open in other tabs. Keep the
        # existing well-formed cookie until expiry or successful sign-in; every
        # POST still requires an exact cookie/form match before authentication.
        token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is None:
            token = auth.new_csrf()
        lock = auth.lock_status(settings)
        response = app.make_response(
            render_template(
                "login.html",
                title="Sign in",
                csrf=token,
                admin_configured=auth.load_credentials(settings) is not None,
                credential_problem=auth.credential_problem(settings),
                totp_enabled=auth.totp_enabled(settings),
                locked_for=lock["remaining"],
                clock_moved=lock["discarded"],
                lock_minutes=auth.LOCK_SECONDS // 60,
                machine_clock=auth.machine_clock(),
                message=message,
                level=level,
            )
        )
        if level == "error" and request.method == "POST":
            response.status_code = 401
        response.set_cookie(
            LOGIN_CSRF_COOKIE,
            token,
            httponly=True,
            samesite="Strict",
            max_age=600,
            path="/",
        )
        return response

    @app.post("/logout")
    def logout() -> Response:
        session = getattr(g, "session", None)
        log("logout", status="ok")
        store.destroy(session.token if session else None)
        response = redirect(url_for("login"))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.errorhandler(SocialError)
    def social_not_found(exc: SocialError) -> Response:
        """A pack folder that is absent or unreadable sends the owner back with the reason.

        Every POST route already turns its module's error into a flash, but a *detail*
        page reads the pack straight from disk: rename or half-delete one and the link on
        the list page returned a 500, which is the failure shape an owner reads as "the
        panel is broken" and reaches for a restart over. The words are the social
        module's own, so the answer names the file it could not read.
        """
        path = request.path or ""
        home = (
            "youtube_page"
            if path.startswith("/youtube")
            else "instagram_page"
            if path.startswith("/instagram")
            else "dashboard"
        )
        if request.endpoint == home:
            # Redirecting a page to itself is a loop, and the dashboard reads every
            # pack on disk: one unreadable file would make the panel unopenable.
            return app.make_response((f"Cannot open that pack: {exc}", 404))
        return redirect(flash_url(home, f"Cannot open that pack: {exc}", "error"))

    # -- dashboard -----------------------------------------------------

    @app.get("/")
    def dashboard() -> str:
        latest = _latest_run(settings)
        lock_path = (settings.logs_root / "ai" / "generate.lock").resolve()
        lock = None
        if lock_path.exists():
            holder = read_holder(lock_path)
            lock = {
                "holder": holder,
                "stale": is_stale(lock_path),
            }
        memory = system_memory()
        available = memory.get("available_mb")
        low_ram = (
            available is not None
            and settings.min_free_ram_mb > 0
            and available < settings.min_free_ram_mb
        )
        social = _social_todo(settings)
        return render_template(
            "dashboard.html",
            **page_context("Dashboard", "dashboard"),
            pending=repo().pending_publication_count(),
            published=repo().brief_count(status="ok", publish_status="published"),
            latest_run=latest,
            memory=memory,
            low_ram=low_ram,
            min_free_ram_mb=settings.min_free_ram_mb,
            backup=last_backup(settings),
            restore_card=_dashboard_restore(settings),
            actions=read_actions(settings, limit=8),
            model_lock=lock,
            feeds_root=str(settings.exports_root / "briefs"),
            notification_file=str(notifications.pending_path(settings)),
            instagram_to_post=social["instagram_to_post"],
            instagram_ready_count=social["instagram_ready_count"],
            youtube_ready=social["youtube_ready"],
            youtube_incomplete_count=social["youtube_incomplete_count"],
        )

    @app.post("/backup")
    def backup_now() -> Response:
        try:
            path = backup_database(settings, reason=f"panel {g.session.admin_id}")
        except Exception as exc:
            log("backup", status="failed", detail=str(exc))
            return redirect(flash_url("dashboard", f"Backup failed: {exc}", "error"))
        log("backup", status="ok", detail=path.name)
        return redirect(flash_url("dashboard", f"Backup written: {path.name}"))

    # -- CMS -----------------------------------------------------------

    @app.get("/cms")
    def cms() -> str:
        pending = [brief_view(row) for row in repo().list_pending(limit=100)]
        published = [brief_view(row) for row in repo().list_published(limit=12)]
        return render_template(
            "cms.html",
            **page_context("Review queue", "cms"),
            pending=pending,
            published=published,
        )

    @app.post("/cms/<brief_id>/approve")
    def cms_approve(brief_id: str) -> Response:
        try:
            result = approve_brief(
                settings,
                repo(),
                brief_id,
                actor=g.session.admin_id,
                remote_addr=request.remote_addr or "",
                override_reason=request.form.get("override_reason", ""),
            )
        except PublishError as exc:
            if exc.kind != "verification_blocked":
                # A gate refusal already sits in the log as ``verification_blocked``, carrying the
                # report id and the blocker breakdown. Writing a second row as ``failed`` would
                # double the entry and colour the dashboard red for the one outcome this button is
                # supposed to produce when a piece is not ready.
                log("publish", status="failed", detail=str(exc), brief_id=brief_id)
            return redirect(flash_url("cms", f"Cannot publish: {exc}", "error"))
        refresh_notification()
        if result["status"] == "published":
            verification = result.get("verification") or {}
            note = ""
            if verification.get("overridden"):
                note = (
                    f" Verification said no ({verification.get('override_for')}); overridden with"
                    f" “{verification.get('override_reason')}”."
                )
            elif verification.get("status") == "failed":
                note = f" Verification failed to run: {verification.get('error')}."
            return redirect(
                flash_url(
                    "cms",
                    f"Published {result['brief_id']} and ran deploy "
                    f"({result['deploy'].get('mode')}).{note}",
                )
            )
        return redirect(
            flash_url(
                "cms",
                f"Deploy failed for {result['brief_id']}; it is pending again.",
                "error",
            )
        )

    @app.post("/cms/<brief_id>/verify")
    def cms_verify(brief_id: str) -> Response:
        """Build and store the pre-approval report, then say what it found."""
        if repo().resolve_brief(brief_id) is None:
            return redirect(flash_url("cms", f"No brief {brief_id}.", "error"))
        try:
            report = report_for_brief(repo().conn, brief_id)
        except Exception as exc:  # a failed check must not take the panel down
            log("verification", status="failed", detail=str(exc), brief_id=brief_id)
            return redirect(
                flash_url("cms", f"Verification could not run: {exc}", "error")
            )
        log(
            "verification",
            status=report["verdict"],
            detail=report["reason"],
            brief_id=brief_id,
            report_id=report["report_id"],
            blockers=len(report["blockers"]),
            warnings=len(report["warnings"]),
        )
        return redirect(
            flash_url(
                "cms",
                f"Verification for {brief_id}: {report['verdict']} — {report['reason']}"
                f" ({len(report['blockers'])} blocker(s), {len(report['warnings'])} warning(s)).",
                "ok" if report["ready_for_approval"] else "error",
            )
        )

    @app.get("/cms/<brief_id>/report.md")
    def cms_report(brief_id: str) -> Response:
        """The report as Markdown, computed now. Reads only; nothing is stored or published."""
        if repo().resolve_brief(brief_id) is None:
            abort(404)
        try:
            report = build_report(repo().conn, brief_id=brief_id)
        except Exception as exc:
            return Response(
                f"# Verification failed\n\nThe report for {brief_id} could not be built: {exc}\n",
                mimetype="text/plain",
                status=500,
            )
        return Response(render_markdown(report), mimetype="text/plain")

    @app.post("/cms/<brief_id>/reject")
    def cms_reject(brief_id: str) -> Response:
        try:
            result = reject_brief(
                settings,
                repo(),
                brief_id,
                actor=g.session.admin_id,
                remote_addr=request.remote_addr or "",
                reason=request.form.get("reason", ""),
            )
        except PublishError as exc:
            log("reject", status="failed", detail=str(exc), brief_id=brief_id)
            return redirect(flash_url("cms", f"Cannot reject: {exc}", "error"))
        refresh_notification()
        return redirect(
            flash_url(
                "cms",
                f"Rejected and deleted {result['brief_id']} "
                f"({len(result['removed_files'])} file(s) removed).",
            )
        )

    # -- Instagram -----------------------------------------------------

    @app.get("/instagram")
    def instagram_page() -> str:
        published = repo().list_published(limit=50)
        packs = instagram.list_packs(settings)[:24]
        selected = request.args.get("brief", "")
        return render_template(
            "instagram.html",
            **page_context("Instagram agent", "instagram"),
            published=published,
            packs=packs,
            selected=selected,
            image_root="/media/instagram",
        )

    @app.post("/instagram/generate")
    def instagram_generate() -> Response:
        brief_id = request.form.get("brief_id", "").strip()
        if not brief_id:
            return redirect(flash_url("instagram_page", "Choose a published brief", "error"))
        return start_job(
            "instagram",
            f"Instagram pack for {brief_id}",
            lambda current, job: {
                "pack_id": instagram.generate_pack(
                    settings,
                    current,
                    brief_id,
                    images=True,
                    on_progress=job.progress,
                )["pack_id"]
            },
            fallback="instagram_page",
        )

    @app.get("/instagram/<brief_id>/<pack_stamp>")
    def instagram_detail(brief_id: str, pack_stamp: str) -> str:
        pack = instagram.load_pack(settings, f"{brief_id}/{pack_stamp}")
        return render_template(
            "instagram_detail.html",
            **page_context(f"Instagram {pack_stamp}", "instagram"),
            pack=pack,
            brief_id=brief_id,
            pack_stamp=pack_stamp,
            image_root="/media/instagram",
        )

    @app.post("/instagram/<brief_id>/<pack_stamp>/choose")
    def instagram_choose(brief_id: str, pack_stamp: str) -> Response:
        try:
            chosen = instagram.choose_image(
                settings,
                f"{brief_id}/{pack_stamp}",
                request.form.get("image", ""),
            )
        except instagram.InstagramError as exc:
            return redirect(
                flash_url("instagram_detail", str(exc), "error", brief_id=brief_id, pack_stamp=pack_stamp)
            )
        # The choice is the one image that goes out, and it overwrites the previous one without asking,
        # so it is recorded the way ``instagram_posted`` and ``instagram_ready`` are: the pack, the file,
        # the signed-in name. #69g's route audit found this press and the two deletes writing a file
        # under ``data\social`` with no line in ``actions.jsonl`` at all.
        log(
            "instagram_choose",
            status="ok",
            brief_id=brief_id,
            detail=f"{chosen['pack_id']} -> {chosen['image']}",
        )
        return redirect(
            flash_url(
                "instagram_detail",
                f"Saved {chosen['image']} with the caption pack.",
                brief_id=brief_id,
                pack_stamp=pack_stamp,
            )
        )

    @app.post("/instagram/<brief_id>/<pack_stamp>/regenerate")
    def instagram_regenerate(brief_id: str, pack_stamp: str) -> Response:
        pack_id = f"{brief_id}/{pack_stamp}"
        return start_job(
            "instagram",
            f"Regenerate images {pack_id}",
            # The job runner already owns a connection for this thread, and the cards are drawn from
            # stored rows — handing it over keeps a regeneration to one SQLite connection.
            lambda current, job: {
                "pack_id": instagram.regenerate_images(
                    settings, pack_id, repo=current, on_progress=job.progress
                )["pack_id"]
            },
            fallback="instagram_page",
        )

    @app.post("/instagram/<brief_id>/<pack_stamp>/review")
    def instagram_review(brief_id: str, pack_stamp: str) -> Response:
        pack_id = f"{brief_id}/{pack_stamp}"
        return start_job(
            "instagram",
            f"Review {pack_id}",
            lambda _current, _job: {
                "pack_id": pack_id,
                "review": instagram.review_pack(settings, pack_id),
            },
            fallback="instagram_page",
        )

    @app.post("/instagram/<brief_id>/<pack_stamp>/delete")
    def instagram_delete(brief_id: str, pack_stamp: str) -> Response:
        try:
            instagram.delete_pack(settings, f"{brief_id}/{pack_stamp}")
        except instagram.InstagramError as exc:
            return redirect(flash_url("instagram_page", str(exc), "error"))
        # ``shutil.rmtree`` on a folder of generated work, so the record says which pack went and who
        # said so -- the same reason ``reject`` is audited. (#69g audit.)
        log("instagram_delete", status="ok", detail=f"{brief_id}/{pack_stamp}", brief_id=brief_id)
        return redirect(flash_url("instagram_page", "Instagram pack deleted."))

    @app.post("/instagram/<brief_id>/<pack_stamp>/ready")
    def instagram_ready(brief_id: str, pack_stamp: str) -> Response:
        try:
            ready = instagram.build_ready_pack(settings, f"{brief_id}/{pack_stamp}")
        except instagram.InstagramError as exc:
            return redirect(
                flash_url(
                    "instagram_detail", str(exc), "error",
                    brief_id=brief_id, pack_stamp=pack_stamp,
                )
            )
        log("instagram_ready", status="ok", detail=str(ready), brief_id=brief_id)
        return redirect(
            flash_url(
                "instagram_detail", "Ready-to-post folder rebuilt.",
                brief_id=brief_id, pack_stamp=pack_stamp,
            )
        )

    @app.post("/instagram/<brief_id>/<pack_stamp>/posted")
    def instagram_posted(brief_id: str, pack_stamp: str) -> Response:
        try:
            posted = instagram.mark_posted(
                settings, f"{brief_id}/{pack_stamp}", actor=g.session.admin_id
            )
        except instagram.InstagramError as exc:
            return redirect(
                flash_url(
                    "instagram_detail", str(exc), "error",
                    brief_id=brief_id, pack_stamp=pack_stamp,
                )
            )
        log(
            "instagram_posted", status="ok", brief_id=brief_id,
            detail=f"{posted['pack_id']} at {posted['posted_at']}",
        )
        return redirect(
            flash_url(
                "instagram_detail", "Marked as posted (manual tracking only).",
                brief_id=brief_id, pack_stamp=pack_stamp,
            )
        )

    @app.post("/instagram/<brief_id>/<pack_stamp>/open-folder")
    def instagram_open_folder(brief_id: str, pack_stamp: str) -> Response:
        pack = instagram.load_pack(settings, f"{brief_id}/{pack_stamp}")
        target = pack["ready_dir"] if pack.get("ready_exists") else pack["directory"]
        # Opening a folder changes no data, and it is still audited, because it is the one action here
        # that leaves the machine's own window on screen and because ``/studio/media`` already records
        # its identical press this way. (#69g audit; :func:`open_folder` writes the line.)
        return open_folder(
            target,
            "instagram_detail",
            action="instagram_open",
            audit={"brief_id": brief_id},
            brief_id=brief_id,
            pack_stamp=pack_stamp,
        )

    # -- YouTube -------------------------------------------------------

    @app.get("/youtube")
    def youtube_page() -> str:
        published = repo().list_published(limit=50)
        packs = youtube.list_youtube_packs(settings)[:12]
        return render_template(
            "youtube.html",
            **page_context("YouTube agent", "youtube"),
            published=published,
            packs=packs,
        )

    @app.post("/youtube/generate")
    def youtube_generate() -> Response:
        brief_ids = [item for item in request.form.getlist("brief_id") if item][:4]
        label = request.form.get("label", "").strip() or None
        return start_job(
            "youtube",
            "YouTube weekly pack",
            lambda current, job: {
                "pack_name": youtube.generate_weekly_pack(
                    settings,
                    current,
                    brief_ids=brief_ids or None,
                    label=label,
                    on_progress=job.progress,
                )["pack_name"]
            },
            fallback="youtube_page",
        )

    @app.get("/youtube/<pack_name>")
    def youtube_detail(pack_name: str) -> str:
        pack = youtube.load_youtube_pack(settings, pack_name)
        return render_template(
            "youtube_detail.html",
            **page_context(f"YouTube {pack_name}", "youtube"),
            pack=pack,
        )

    @app.get("/youtube/<pack_name>/download")
    def youtube_download(pack_name: str) -> Response:
        pack = youtube.load_youtube_pack(settings, pack_name)
        path = Path(pack["script_path"]).resolve()
        if not path.is_file():
            abort(404)
        return send_file(
            path, as_attachment=True, download_name=f"lexbrief-youtube-{pack_name}.md"
        )

    @app.post("/youtube/<pack_name>/delete")
    def youtube_delete(pack_name: str) -> Response:
        try:
            youtube.delete_youtube_pack(settings, pack_name)
        except youtube.YouTubeError as exc:
            return redirect(flash_url("youtube_page", str(exc), "error"))
        log("youtube_delete", status="ok", detail=pack_name)  # see ``instagram_delete`` above (#69g)
        return redirect(flash_url("youtube_page", "YouTube pack deleted."))

    @app.post("/youtube/<pack_name>/ready")
    def youtube_ready(pack_name: str) -> Response:
        try:
            ready = youtube.build_ready_pack(settings, pack_name)
        except (youtube.YouTubeError, FileNotFoundError) as exc:
            return redirect(flash_url("youtube_detail", str(exc), "error", pack_name=pack_name))
        # The week is named because a record saying only "a ready folder was built" cannot be read back
        # against the folder it built. (#69g audit, same field ``youtube_open`` uses.)
        log("youtube_ready", status="ok", detail=str(ready), pack=pack_name)
        return redirect(
            flash_url("youtube_detail", "Ready-to-record folder rebuilt.", pack_name=pack_name)
        )

    @app.post("/youtube/<pack_name>/open-folder")
    def youtube_open_folder(pack_name: str) -> Response:
        pack = youtube.load_youtube_pack(settings, pack_name)
        target = pack["ready_dir"] if pack.get("ready_exists") else pack["directory"]
        # :func:`open_folder` writes the record -- see ``instagram_open_folder`` above for the reason
        # an Explorer press is audited at all. (#69g audit.)
        return open_folder(
            target,
            "youtube_detail",
            action="youtube_open",
            audit={"pack": pack_name},
            pack_name=pack_name,
        )

    # -- distribution ---------------------------------------------------
    #
    # Nothing on this page decides whether a send is allowed. Each route hands the decision to the
    # module that owns the fact — :mod:`lexbrief.distribute.controls` for the pause and the opt-in,
    # :mod:`lexbrief.distribute.credentials` and :mod:`lexbrief.distribute.packages` for what is ready,
    # :mod:`lexbrief.distribute.ship` for the run — because a second implementation of "may this go
    # out" is a second thing that can be wrong, and it is the one thing this page must never get wrong.
    # The heavy work (a deploy, a carousel deck) goes through the job queue for the same reason model
    # calls do: one at a time on an 8 GB host, and visible while it runs.

    def pick(value: Any, allowed: Any) -> str:
        """One form or query value, kept only if the ledger knows that name.

        Filters arrive from a URL the owner can edit, and :func:`lexbrief.distribute.store.list_rows`
        raises on an unknown platform instead of guessing. A page that fails on a typo is worse than a
        page that quietly keeps its defaults, so the wrong word is dropped here rather than passed on.
        """
        name = str(value or "").strip().lower()
        return name if name in set(allowed) else ""

    def refusal(
        exc: BaseException, endpoint: str = "distribute_page", hint: str = "", **values: Any
    ) -> Response:
        """Flash the distribution module's own words, instead of paraphrasing a refusal.

        ``needs_confirmation`` and ``needs_reason`` are the two kinds where nothing went wrong: the
        owner has not yet said the thing the module asks for. Those read as a warning, matching the
        split :mod:`lexbrief.distribute_cli` makes between "you did not ask properly" and "the channel
        said no". The words are kept verbatim because they are the same words the CLI prints, and the
        control module names its own flags in them — so ``hint`` adds where that lives in the browser
        rather than rewriting the sentence away from its source.
        """
        kind = str(getattr(exc, "kind", ""))
        level = "warn" if kind in {"needs_confirmation", "needs_reason"} else "error"
        message = str(exc)[:500] + (" " + hint if hint else "")
        return redirect(flash_url(endpoint, message, level, **values))

    def brief_from_form(default: str = "") -> str:
        return str(request.form.get("brief_id") or request.args.get("brief") or default).strip()

    @app.get("/distribute")
    def distribute_page() -> str:
        published = repo().list_published(limit=25)
        wanted = str(request.args.get("brief", "")).strip()
        if not wanted and published:
            # The newest published brief, not an empty picker: an owner arriving here has usually just
            # approved something, and a page that answers "choose a brief" first looks like it knows
            # nothing when the ledger knows plenty. ``?brief=`` still overrides.
            wanted = str(published[0]["brief_id"])
        view = ship.overview(repo().conn, settings, brief_id=wanted)
        return render_template(
            "distribute.html",
            **page_context("Channels", "distribute"),
            view=view,
            state=view["pause"],
            ledger=view["ledger"],
            brief_id=wanted,
            published=published,
            platform_names=list(ledger_store.PLATFORMS),
            state_names=list(ledger_store.STATES),
            out_states=sorted(ledger_store.OUT_STATES),
            rows=ledger_store.list_rows(
                repo().conn,
                platform=pick(request.args.get("platform"), ledger_store.PLATFORMS),
                state=pick(request.args.get("state"), ledger_store.STATES),
                out_only=request.args.get("out") == "1",
                limit=40,
            ),
        )

    @app.post("/distribute/pause")
    def distribute_pause() -> Response:
        platform = str(request.form.get("platform", "")).strip()
        reason = str(request.form.get("reason", "")).strip()
        try:
            controls.pause(
                repo().conn, actor=g.session.admin_id, reason=reason, platform=platform
            )
        except ship.REFUSALS as exc:
            return refusal(exc, "distribute_page", brief=brief_from_form())
        held = "every channel" if platform in ("", controls.MASTER) else platform
        log(
            "pause",
            status="paused",
            detail=f"{held} held from the panel: {reason or 'no reason given'}",
        )
        return redirect(
            flash_url(
                "distribute_page",
                f"Publishing held for {held}. Nothing leaves this machine until you release it;"
                " packages still build, and the ledger records each send as held.",
                "warn",
                brief=brief_from_form(),
            )
        )

    @app.post("/distribute/resume")
    def distribute_resume() -> Response:
        platform = str(request.form.get("platform", "")).strip()
        reason = str(request.form.get("reason", "")).strip()
        try:
            controls.resume(
                repo().conn, actor=g.session.admin_id, reason=reason, platform=platform
            )
        except ship.REFUSALS as exc:
            return refusal(exc, "distribute_page", brief=brief_from_form())
        held = "every channel" if platform in ("", controls.MASTER) else platform
        log(
            "resume",
            status="ok",
            detail=f"{held} released from the panel: {reason or 'no reason given'}",
        )
        return redirect(
            flash_url(
                "distribute_page",
                f"Publishing released for {held}. Nothing sends by itself: the opt-in is a"
                " separate switch, per channel, and this press only made the next one possible.",
                brief=brief_from_form(),
            )
        )

    @app.post("/distribute/auto")
    def distribute_auto() -> Response:
        platform = pick(request.form.get("platform"), ledger_store.PLATFORMS)
        if not platform:
            return redirect(
                flash_url("distribute_page", "Choose which channel you mean.", "warn")
            )
        enabled = request.form.get("action") == "on"
        reason = str(request.form.get("reason", "")).strip()
        try:
            values = controls.set_automatic(
                repo().conn,
                platform,
                enabled=enabled,
                actor=g.session.admin_id,
                confirm=request.form.get("i_understand") is not None,
                reason=reason,
            )
        except ship.REFUSALS as exc:
            return refusal(
                exc,
                "distribute_page",
                hint=(
                    " Tick the box on that channel's row — it is the panel's copy of the flag the"
                    " message names — and write a reason."
                ),
                brief=brief_from_form(),
            )
        entry = dict(dict(values.get("platforms") or {}).get(platform) or {})
        on = bool(entry.get("automatic"))
        # The row records what the owner wants; the catalogue records what the platform is allowed to
        # do alone. Saying only the first would let an owner believe a schedule can now post to
        # LinkedIn, which is the one thing this build promises it will never do.
        note = (
            ""
            if not on or ship.automation_allowed(platform)
            else " The provider catalogue declares this a manual route, so a scheduled run will"
                 " still defer it and wait for you."
        )
        log(
            "auto",
            status="opted_in" if on else "opted_out",
            detail=f"{platform} unattended publishing "
                   f"{'on' if on else 'off'} from the panel: {reason or 'no reason given'}",
        )
        return redirect(
            flash_url(
                "distribute_page",
                f"{platform} unattended publishing is {'ON' if on else 'off'}.{note}",
                "warn" if on else "ok",
                brief=brief_from_form(),
            )
        )

    @app.post("/distribute/packages")
    def distribute_packages() -> Response:
        wanted = brief_from_form()
        if not wanted:
            return redirect(flash_url("distribute_page", "Pick a brief first.", "warn"))
        actor = g.session.admin_id
        remote = request.remote_addr or ""
        chosen = [
            name
            for name in (
                pick(value, ledger_store.PLATFORMS) for value in request.form.getlist("platform")
            )
            if name
        ]
        deck = request.form.get("deck") is not None

        def work(current: Any, job: Any) -> dict[str, Any]:
            report = ship.ensure_packages(
                current.conn,
                settings,
                brief_id=wanted,
                actor=actor,
                platforms=chosen,
                deck=deck,
            )
            append_action(
                settings,
                "packages",
                actor=actor,
                status="ok" if not report["outstanding"] else "partial",
                brief_id=wanted,
                detail="ready=" + (",".join(report["ready"]) or "-")
                + " outstanding=" + (",".join(report["outstanding"]) or "-")
                + " (nothing was sent)",
                remote_addr=remote,
            )
            return {
                "brief_id": wanted,
                "summary": "ready: " + (", ".join(report["ready"]) or "nothing"),
                "lines": ship.render_markdown(report),
            }

        return start_job(
            "packages",
            f"Build packages for {wanted}",
            work,
            fallback="distribute_page",
        )

    @app.post("/distribute/ship")
    def distribute_ship() -> Response:
        wanted = brief_from_form()
        if not wanted:
            return redirect(flash_url("distribute_page", "Pick a brief first.", "warn"))
        actor = g.session.admin_id
        remote = request.remote_addr or ""
        chosen = [
            name
            for name in (
                pick(value, ledger_store.PLATFORMS) for value in request.form.getlist("platform")
            )
            if name
        ]
        deck = request.form.get("deck") is not None

        def work(current: Any, job: Any) -> dict[str, Any]:
            report = ship.ship(
                current.conn,
                settings,
                brief_id=wanted,
                platforms=chosen,
                actor=actor,
                deck=deck,
            )
            append_action(
                settings,
                "ship",
                actor=actor,
                status="ok" if not report["failed"] else "partial",
                brief_id=wanted,
                detail=report["summary"][:400],
                remote_addr=remote,
            )
            return {
                "brief_id": wanted,
                "summary": report["summary"],
                "lines": ship.render_markdown(report),
            }

        return start_job("ship", f"Ship {wanted}", work, fallback="distribute_page")

    @app.post("/distribute/<platform>/<brief_id>/mark-posted")
    def distribute_mark_posted(platform: str, brief_id: str) -> Response:
        """Record the owner's own word that a manual channel went out.

        The state this writes is ``marked_posted``, not ``published``, and the ledger keeps the
        difference: one is the platform's answer, the other is a person saying they posted. That is
        why :func:`lexbrief.distribute.ship.mark_posted` also stores ``verified`` false — this build
        did not read the post back, and a report that blurs the two is how an owner ends up trusting
        a number that was never checked.
        """
        try:
            record = ship.mark_posted(
                repo().conn,
                settings,
                platform=platform,
                brief_id=brief_id,
                url=str(request.form.get("url", "")).strip(),
                note=str(request.form.get("note", "")).strip(),
                actor=g.session.admin_id,
                force=request.form.get("force") is not None,
            )
        except ship.REFUSALS as exc:
            return refusal(
                exc,
                "distribute_page",
                hint=(
                    " Tick “replace” on this row if that post is gone and this one takes its place."
                )
                if str(getattr(exc, "kind", "")) == "already_published"
                else "",
                brief=brief_id,
            )
        log(
            "mark_posted",
            status="marked",
            brief_id=brief_id,
            detail=f"{record['platform']} recorded as posted by the owner"
                   + (f" at {record['url']}" if record.get("url") else ""),
        )
        return redirect(
            flash_url(
                "distribute_page",
                f"{record['platform']} for {brief_id} is now marked posted on the owner's word."
                " The ledger keeps it apart from a platform's own answer and counts it unverified.",
                brief=brief_id,
            )
        )

    @app.post("/distribute/<platform>/<brief_id>/open-folder")
    def distribute_open_folder(platform: str, brief_id: str) -> Response:
        try:
            measured = packages.contents(
                settings, platform, brief_id=brief_id, conn=repo().conn
            )
        except ship.REFUSALS as exc:
            return refusal(exc, "distribute_page", brief=brief_id)
        folder = str(measured["directory"] or "").strip()
        if not folder:
            # The two pack channels report an empty folder for a brief nothing has ever been built for,
            # and an empty string resolves to whatever directory the panel was started from -- Explorer
            # would have opened the source tree and the record would have called it a package. The
            # module's own reason is the sentence, because it knows which of the five channels this is.
            log(
                "distribute",
                status="open-refused",
                detail="",
                platform=platform,
                brief_id=brief_id,
            )
            return redirect(
                flash_url("distribute_page", measured["why"], "error", brief=brief_id)
            )
        # Which package the owner went to look at, in the same shape ``/studio/media`` records its own
        # Explorer press. ``open-refused`` matters most here of the four callers: a channel's folder is
        # only there once something has been built into it, and a pack that was cleaned up should read as
        # a press on a missing folder rather than as a window that opened. (#69g audit.)
        return open_folder(
            folder,
            "distribute_page",
            action="distribute",
            audit={"platform": platform, "brief_id": brief_id},
            brief=brief_id,
        )

    # -- studio ---------------------------------------------------------

    def backup_or_refuse(
        action: str, endpoint: str, reason: str, **values: Any
    ) -> tuple[Any, Response | None]:
        """A verified copy before a write, or the refusal that explains there is none.

        The panel's version of :func:`scripts.seo._backup_or_refuse` and its twins in
        ``creative.py`` and ``evidence.py``: those return an exit code and this returns a redirect, but
        the rule is identical and deliberately not the panel's to soften -- a press that cannot make a
        copy it could restore does not touch the database. ``backup_database`` verifies what it wrote,
        so a full disk stops a press for a reason the owner can act on rather than halfway through an
        ``UPDATE``.

        ``(copy, None)`` on success, ``(None, redirect)`` on failure, so the ordinary path reads first
        and the aborting one is one line. ``**values`` go to both the audit row and the flash's query
        string, which is what makes ``actions.jsonl`` and the screen the owner lands on describe the
        same piece.
        """
        try:
            return backup_database(settings, reason=reason), None
        except Exception as exc:  # noqa: BLE001 - the CLI refuses to write on the same grounds
            log(action, status="backup_failed", detail=f"{reason}: {type(exc).__name__}: {exc}", **values)
            return None, redirect(
                flash_url(
                    endpoint,
                    f"Backup failed, so nothing was written: {type(exc).__name__}: {exc}",
                    "error",
                    **values,
                )
            )

    # State words mean the same colour across these pages or they mean nothing, and the two
    # formatters exist because ``restore.describe`` reports an unknown age as ``-1`` while the
    # stylesheet has no word for a negative number.
    app.jinja_env.filters["badge"] = _badge
    app.jinja_env.filters["size"] = _human_size
    app.jinja_env.filters["ago"] = _human_age
    app.jinja_env.filters["moment"] = _moment
    app.jinja_env.filters["band"] = _diff_band

    # Phases 2-7 each grew a studio with a CLI and no page. These routes are the same readings
    # with a URL. Every ``GET`` here is a read: each module keeps a writer next to the function
    # used there -- ``seo_studio.store``, ``media_library.verify(repair=True)``,
    # ``source_health.observe``, ``report_for_brief``, ``analytics_store`` ingestion,
    # ``video_tools.capabilities(include_check=True)`` -- and none of those is reachable from a
    # GET. A page load that altered a record, created a directory or spent a model call is the
    # exact failure this panel has been built against since the first commit, so what a page
    # cannot do it says in words and names the command that can.
    #
    # #69b begins the other half and #69c finishes it for these two pages: the writes that belong
    # on them arrive as POST controls, each one the same call its CLI verb makes with the same
    # arguments, each refusing to run without a token, and each taking a verified backup first when
    # the command does. What a press still cannot do is reach a model, a platform or a network --
    # every control below is arithmetic and header reads over stored rows and stored files.

    @app.get("/studio")
    def studio() -> str:
        return render_template(
            "studio.html",
            **page_context("Studio", "studio"),
            **_studio_hub(repo().conn, settings, request.args.get("move", "").strip()),
        )

    @app.post("/studio/move")
    def studio_move() -> Response:
        """Move one piece along the lifecycle, and let the lifecycle decide whether it may.

        :meth:`lexbrief.content.items.ContentStore.transition` is the same call
        ``scripts\\content.cmd move`` makes, and it is the only authority here: the card offers the
        states ``allowed_next`` lists, but a hand-made POST to a state off that list is refused by
        :class:`~lexbrief.content.lifecycle.IllegalTransition` with its own sentence, which this
        route flashes rather than paraphrases. No backup is taken, because the command takes none
        either -- a move appends a ``content_states`` row and can be moved back along the same
        edges, and the rotation in ``data\\backups`` is fourteen copies deep, so a copy per click
        would spend it on bookkeeping. What the panel adds over the console is the session's own
        name in ``actions.jsonl``.
        """
        item_id = str(request.form.get("item", "")).strip()
        target = str(request.form.get("to_state", "")).strip()
        reason = str(request.form.get("reason", "")).strip()
        store = ContentStore(repo().conn)
        if not item_id or store.get(item_id) is None:
            return redirect(
                flash_url(
                    "studio",
                    f"No content item {item_id or '(none chosen)'} — nothing was moved.",
                    "error",
                )
            )
        try:
            result = store.transition(
                item_id, target, reason=reason, actor=g.session.admin_id
            )
        except (lifecycle.IllegalTransition, ContentError) as exc:
            log(
                "content-move",
                status="refused",
                detail=str(exc)[:400],
                item_id=item_id,
                target=target,
            )
            return redirect(
                # "refused", not "refused this move": one of these two refusals is for a move the
                # lifecycle permits, and the module's own sentence says which -- the lead-in has to
                # stay neutral enough to carry either.
                flash_url("studio", f"The lifecycle refused: {exc}", "error", move=item_id)
            )
        if not result["changed"]:
            return redirect(
                flash_url(
                    "studio",
                    f"{item_id} was already {lifecycle.label(target)}; nothing was written.",
                    "warn",
                    move=item_id,
                )
            )
        log(
            "content-move",
            status="moved",
            detail=f"{result['from']} -> {result['state']}: {reason or 'no reason given'}",
            item_id=item_id,
            from_state=result["from"],
            to_state=result["state"],
            reason=reason,
        )
        note = (
            f" with the reason “{reason}”." if reason else "."
        )
        return redirect(
            flash_url(
                "studio",
                f"{item_id}: {lifecycle.label(result['from'])} → {lifecycle.label(result['state'])}."
                f" Recorded in the piece's state history by {g.session.admin_id}{note}"
                " Move it back from the same card if that was not the intent.",
                move=item_id,
            )
        )

    @app.get("/studio/evidence")
    def studio_evidence() -> str:
        return render_template(
            "studio_evidence.html",
            **page_context("Evidence ledger", "studio"),
            **_evidence_page(repo().conn, request.args.get("item", "").strip()),
        )

    @app.post("/studio/evidence/verify")
    def studio_evidence_verify() -> Response:
        """Build and store the report for one piece: ``evidence.cmd report --item``.

        The review queue's Verify button answers for a *brief*; this answers for the content item,
        which is the row the ledger, the SEO record and the media library all hang off. Still no
        backup, still matching that command: ``store_report`` appends a row and
        :func:`~lexbrief.evidence.report.latest_report` reads the newest, so a press cannot destroy
        an earlier verdict — it can only add a later one, which is what it is for.
        """
        item_id = str(request.form.get("item", "")).strip()
        if not item_id or ContentStore(repo().conn).get(item_id) is None:
            return redirect(
                flash_url(
                    "studio_evidence",
                    f"No content item {item_id or '(none chosen)'} — no report was written.",
                    "error",
                )
            )
        try:
            report = report_for_item(repo().conn, item_id)
        except Exception as exc:  # noqa: BLE001 - a failed check must not take the panel down
            log("verification", status="failed", detail=str(exc)[:400], item_id=item_id)
            return redirect(
                flash_url(
                    "studio_evidence",
                    f"Verification could not run: {exc}",
                    "error",
                    item=item_id,
                )
            )
        log(
            "verification",
            status=report["verdict"],
            detail=report["reason"],
            item_id=item_id,
            report_id=report["report_id"],
            blockers=len(report["blockers"]),
            warnings=len(report["warnings"]),
        )
        return redirect(
            flash_url(
                "studio_evidence",
                f"Report {report['report_id']} for {item_id}: {report['verdict']} - {report['reason']}"
                f" ({len(report['blockers'])} blocker(s), {len(report['warnings'])} warning(s))."
                " Stored; the block above is that row.",
                # The same colouring ``cms_verify`` uses for the same fact: the press succeeded, and
                # what it found says the piece is not ready. Two screens reading one verdict in two
                # colours is how an owner starts trusting the wrong one.
                "ok" if report["ready_for_approval"] else "error",
                item=item_id,
            )
        )

    @app.post("/studio/evidence/claim")
    def studio_evidence_claim() -> Response:
        """Record an owner decision on one claim: ``evidence.cmd status``, backup and all.

        Two rules the press inherits rather than invents. :meth:`EvidenceLedger.set_status` refuses
        a blank reason, so a reason is asked for in the form *and* enforced below it — the ledger's
        sentence is what comes back, not a rewritten one. And ``evidence.cmd status`` takes a
        verified backup before it writes, so this does too and refuses to proceed without one:
        unlike a report row, a status change overwrites the ledger's own derivation, and the
        ``owner:`` rationale that replaces it is the thing a later recomputation will hold rather
        than re-derive (:meth:`~lexbrief.evidence.ledger.EvidenceLedger.verify_claim` skips it).
        """
        claim_id = str(request.form.get("claim", "")).strip()
        item_id = str(request.form.get("item", "")).strip()
        status = pick(request.form.get("status"), CLAIM_STATUSES)
        reason = str(request.form.get("reason", "")).strip()
        ledger = EvidenceLedger(repo().conn)
        back = {"item": item_id} if item_id else {}
        if not claim_id or ledger.claim(claim_id) is None:
            return redirect(
                flash_url(
                    "studio_evidence",
                    f"No claim {claim_id or '(none given)'} — nothing was recorded.",
                    "error",
                    **back,
                )
            )
        if not status:
            return redirect(
                flash_url(
                    "studio_evidence",
                    f"“{request.form.get('status', '')}” is not a status the ledger knows.",
                    "error",
                    **back,
                )
            )
        if not reason:
            return redirect(
                flash_url(
                    "studio_evidence",
                    "A manual status change needs a reason: the ledger has to say why.",
                    "warn",
                    **back,
                )
            )
        copy, refused = backup_or_refuse(
            "evidence",
            "studio_evidence",
            "before-panel-evidence-status",
            claim_id=claim_id,
            **back,
        )
        if refused is not None:
            return refused
        try:
            outcome = ledger.set_status(
                claim_id, status, reason=reason, actor=g.session.admin_id
            )
        except EvidenceError as exc:
            log("evidence", status="refused", detail=str(exc)[:400], claim_id=claim_id)
            return redirect(
                flash_url("studio_evidence", f"The ledger refused: {exc}", "error", **back)
            )
        log(
            "evidence",
            status="claim-status",
            detail=f"{claim_id} -> {status}: {reason}",
            claim_id=claim_id,
            item_id=item_id,
            backup=copy.name,
        )
        return redirect(
            flash_url(
                "studio_evidence",
                f"{claim_id} → {status.replace('_', ' ')}, recorded by {g.session.admin_id}:"
                f" “{reason}”. The ledger now holds this as your word — a recompute reports it"
                f" skipped rather than overwriting it. Backup first: {copy.name}",
                **back,
            )
        )

    @app.get("/studio/seo")
    def studio_seo() -> str:
        return render_template(
            "studio_seo.html",
            **page_context("SEO studio", "studio"),
            **_seo_page(repo().conn, settings, request.args.get("item", "").strip()),
        )

    @app.post("/studio/seo/build")
    def studio_seo_build() -> Response:
        """Store one piece's record: the write inside ``scripts\\seo.cmd build --write``.

        Four choices are the CLI's rather than the panel's, because a record the button stores has
        to be the record ``seo.cmd show`` would print. ``base_url`` is :attr:`Settings.feed_url`, the
        value ``build --write`` passes -- ``public_base()`` is what this page *displays* as the
        canonical origin, and only the displayed one would let the button and the command disagree
        about ``canonical_url`` and therefore about the ``canonical_present`` finding. ``exports_dir``
        is ``exports_root/briefs``, which is what makes the headings, links and alt text come off the
        exported file when it exists rather than off the row. A verified backup goes first, because
        that is where the command puts it -- before it knows whether anything will change. And one
        ``utc_now()`` is shared by the build and the write, which is what :func:`build_many` does for a
        sweep: ``store`` stamps ``record["updated_at"] or now``, so passing neither left this page's
        "stored …" column blank on an update -- the first run of this button measured exactly that.
        """
        item_id = str(request.form.get("item", "")).strip()
        if not item_id or ContentStore(repo().conn).get(item_id) is None:
            return redirect(
                flash_url(
                    "studio_seo",
                    f"No content item {item_id or '(none chosen)'} — no record was built.",
                    "error",
                )
            )
        copy, refused = backup_or_refuse(
            "seo", "studio_seo", "before-panel-seo-build", item_id=item_id, item=item_id
        )
        if refused is not None:
            return refused
        stamp = utc_now()
        try:
            record = seo_studio.build_for_item(
                repo().conn,
                item_id,
                base_url=settings.feed_url,
                exports_dir=settings.exports_root / "briefs",
                # One stamp for the build and the write, which is what ``build_many`` gives a sweep.
                # ``store`` falls back to ``record["updated_at"] or now``, so passing neither would
                # blank the column this page prints as "stored …".
                now=stamp,
            )
            outcome = seo_studio.store(repo().conn, record, now=stamp)
        except (seo_studio.SeoError, OSError, ValueError) as exc:
            log(
                "seo",
                status="build-refused",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                item_id=item_id,
                backup=copy.name,
            )
            return redirect(
                flash_url("studio_seo", f"The builder refused: {exc}", "error", item=item_id)
            )
        counts = record.get("counts") or {}
        log(
            "seo",
            status=outcome,
            detail=f"{item_id}: record {outcome} (score {record.get('score')}, "
                   f"{counts.get('blockers', 0)} blocker(s), {counts.get('warnings', 0)} warning(s))",
            item_id=item_id,
            backup=copy.name,
            score=int(record.get("score") or 0),
            blockers=int(counts.get("blockers") or 0),
        )
        return redirect(
            flash_url(
                "studio_seo",
                f"{item_id}: record {outcome} — score {record.get('score')}, "
                f"{counts.get('blockers', 0)} blocker(s), {counts.get('warnings', 0)} warning(s)."
                + (
                    " Nothing was written: the stored record already said this, so its ``updated_at``"
                    " did not move. The backup was still taken, because the command decides before it"
                    " measures."
                    if outcome == "unchanged"
                    else " Read it back above; the findings are the stored row's."
                )
                + f" Backup first: {copy.name}",
                "warn" if counts.get("blockers") else "ok",
                item=item_id,
            )
        )

    @app.post("/studio/seo/ready")
    def studio_seo_ready() -> Response:
        """Walk one piece to ``seo_ready``: ``scripts\\seo.cmd ready``, through the lifecycle.

        :func:`lexbrief.seo.studio.mark_ready` is the only authority here. It refuses rather than
        rewriting: only forward, only along edges :func:`lexbrief.content.lifecycle.route` says exist,
        and not at all while the record still has a blocker. That last one is why this press takes a
        backup the way the command does and why the block it prints is the module's own list of
        findings rather than a summary of them -- the owner needs to see *which* check stands in the
        way. The command leaves ``actor`` at ``"owner"``; the panel passes the signed-in name, which is
        the one thing a browser adds over a console.
        """
        item_id = str(request.form.get("item", "")).strip()
        reason = str(request.form.get("reason", "")).strip()
        if not item_id or ContentStore(repo().conn).get(item_id) is None:
            return redirect(
                flash_url(
                    "studio_seo",
                    f"No content item {item_id or '(none chosen)'} — nothing was moved.",
                    "error",
                )
            )
        copy, refused = backup_or_refuse(
            "seo", "studio_seo", "before-panel-seo-ready", item_id=item_id, item=item_id
        )
        if refused is not None:
            return refused
        try:
            outcome = seo_studio.mark_ready(
                repo().conn, item_id, reason=reason, actor=g.session.admin_id
            )
        except (seo_studio.SeoError, ContentError, lifecycle.IllegalTransition) as exc:
            log(
                "seo",
                status="ready-refused",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                item_id=item_id,
                backup=copy.name,
            )
            return redirect(
                flash_url("studio_seo", f"The lifecycle refused: {exc}", "error", item=item_id)
            )
        if not outcome["moved"]:
            blockers = [str(row.get("code")) for row in list(outcome.get("blockers") or [])]
            log(
                "seo",
                status="ready-held",
                detail=f"{item_id}: not moved -- {outcome['reason']}"
                       + (f" ({', '.join(blockers)})" if blockers else ""),
                item_id=item_id,
                backup=copy.name,
            )
            return redirect(
                flash_url(
                    "studio_seo",
                    f"{item_id}: not moved — {outcome['reason']}."
                    + (f" Blocking findings: {', '.join(blockers)}." if blockers else "")
                    + " Nothing was written; the copy named below is what a restore would go back to.",
                    "warn",
                    item=item_id,
                )
            )
        steps = " → ".join(
            [str(outcome.get("from") or "")] + [str(row.get("to")) for row in outcome["steps"]]
        )
        log(
            "seo",
            status="seo-ready",
            detail=f"{item_id}: {steps} by {g.session.admin_id}: {reason or 'no reason given'}",
            item_id=item_id,
            backup=copy.name,
            score=int(outcome.get("score") or 0),
        )
        return redirect(
            flash_url(
                "studio_seo",
                f"{item_id}: {steps} — scored {outcome.get('score')} and recorded in the piece's state"
                f" history by {g.session.admin_id}. It is SEO-ready, not approved: the approval gate is"
                f" the hub's move card. Backup first: {copy.name}",
                item=item_id,
            )
        )

    @app.get("/studio/media")
    def studio_media() -> str:
        return render_template(
            "studio_media.html",
            **page_context("Media library", "studio"),
            **_media_page(repo().conn, settings, request.args.get("item", "").strip()),
        )

    @app.post("/studio/media/select")
    def studio_media_select() -> Response:
        """Make one card the one its slot uses: ``scripts\\creative.cmd select``.

        :func:`lexbrief.creative.library.select_asset` is the whole decision: it refuses a row that is
        not ``ready`` or whose file has vanished, clears whatever else held that ``(item, role)`` and
        reports those ids back, and writes ``cost_inr: 0.0`` because choosing is not publishing. The
        sentence it refuses with is the one that reaches the owner.

        The asset is looked up before the backup, not after. The CLI cannot do that -- it takes its
        copy before it parses the row -- but a click arrives with the row already on screen, and a
        nonexistent id cannot write anything, so spending one of fourteen backup slots on it would be
        this panel inventing a cost.
        """
        asset_id = str(request.form.get("asset", "")).strip()[:80]
        reason = str(request.form.get("reason", "")).strip()
        item_id = str(request.form.get("item", "")).strip()
        back = {"item": item_id} if item_id else {}
        if not asset_id or media_library.get_asset(repo().conn, asset_id) is None:
            return redirect(
                flash_url(
                    "studio_media",
                    f"No media asset {asset_id or '(none chosen)'} — nothing was selected.",
                    "error",
                    **back,
                )
            )
        copy, refused = backup_or_refuse(
            "media", "studio_media", "before-panel-media-select", asset_id=asset_id, **back
        )
        if refused is not None:
            return refused
        try:
            outcome = media_library.select_asset(repo().conn, asset_id, reason=reason)
        except media_library.LibraryError as exc:
            log(
                "media",
                status="select-refused",
                detail=str(exc)[:400],
                asset_id=asset_id,
                backup=copy.name,
            )
            return redirect(
                flash_url(
                    "studio_media",
                    f"Not selected: {exc} The copy named below was taken before the library said no, "
                    f"because that is the order the command keeps: {copy.name}",
                    "error",
                    **back,
                )
            )
        cleared = [str(row) for row in list(outcome.get("cleared") or [])]
        log(
            "media",
            status="selected",
            detail=f"{outcome['asset_id']} -> {outcome['role']} for {outcome['item_id']}"
                   + (f", deselected {', '.join(cleared)}" if cleared else "")
                   + (f": {reason}" if reason else ""),
            asset_id=asset_id,
            item_id=outcome["item_id"],
            backup=copy.name,
        )
        return redirect(
            flash_url(
                "studio_media",
                f"{outcome['asset_id']} is now the {outcome['role']} asset for {outcome['item_id']}."
                + "".join(f" Deselected {row}." for row in cleared)
                + (" Chosen for: " + reason + "." if reason else "")
                + " Selection is what a ready pack reads; nothing was published or uploaded."
                f" Backup first: {copy.name}",
                item=str(outcome.get("item_id") or item_id),
            )
        )

    @app.post("/studio/media/licence")
    def studio_media_licence() -> Response:
        """Record the owner's rights decision: ``scripts\\creative.cmd review``.

        Three fields, each sent only when the box has something in it, because :func:`mark_reviewed`
        reads ``None`` as "leave that column alone" and ``""`` as "the source never said". That
        distinction is the reason a review can settle a licence without inventing a licence name, and a
        form that blank-padded the unused boxes would erase the difference. Unticking the tick withdraws
        the review and keeps the licence text, exactly as ``--unmark`` does.

        The row itself has no actor column -- ``mark_reviewed`` is a fact about the file and the
        decision, not about who clicked -- so the name goes to ``actions.jsonl`` and the flash says so
        rather than implying the database holds it.
        """
        asset_id = str(request.form.get("asset", "")).strip()[:80]
        item_id = str(request.form.get("item", "")).strip()
        back = {"item": item_id} if item_id else {}
        reviewed = request.form.get("unmark") is None
        licence = str(request.form.get("licence", "")).strip()
        url = str(request.form.get("licence_url", "")).strip()
        attribution = str(request.form.get("attribution", "")).strip()
        if not asset_id or media_library.get_asset(repo().conn, asset_id) is None:
            return redirect(
                flash_url(
                    "studio_media",
                    f"No media asset {asset_id or '(none chosen)'} — no rights decision was recorded.",
                    "error",
                    **back,
                )
            )
        copy, refused = backup_or_refuse(
            "media", "studio_media", "before-panel-media-licence", asset_id=asset_id, **back
        )
        if refused is not None:
            return refused
        try:
            row = media_library.mark_reviewed(
                repo().conn,
                asset_id,
                reviewed=reviewed,
                licence=licence or None,
                licence_url=url or None,
                attribution=attribution or None,
            )
        except media_library.LibraryError as exc:
            log(
                "media",
                status="review-refused",
                detail=str(exc)[:400],
                asset_id=asset_id,
                backup=copy.name,
            )
            return redirect(
                flash_url("studio_media", f"Not reviewed: {exc}", "error", **back)
            )
        log(
            "media",
            status="reviewed" if reviewed else "review-withdrawn",
            detail=f"{asset_id}: licence “{row.get('licence') or 'none stated'}”,"
                   f" attribution “{row.get('attribution') or 'none'}” by {g.session.admin_id}",
            asset_id=asset_id,
            item_id=row.get("item_id") or item_id,
            backup=copy.name,
        )
        return redirect(
            flash_url(
                "studio_media",
                f"{asset_id}: review {'recorded' if reviewed else 'withdrawn'} for the"
                f" {row.get('role')} asset of {row.get('item_id') or 'no piece'}."
                + (
                    f" Licence reads “{row.get('licence')}”."
                    if row.get("licence")
                    else " No licence text was given, so the row still reads as the source never said."
                    if reviewed
                    else ""
                )
                + (" The audit log carries the name; the asset row holds the decision."
                   " A re-render of this card keeps both -- the rights columns are the owner's, not the"
                   " file's." if reviewed else ""),
                item=str(row.get("item_id") or item_id),
            )
        )

    @app.post("/studio/media/verify")
    def studio_media_verify() -> Response:
        """Re-measure rows against files: ``scripts\\creative.cmd verify --repair``.

        The re-check this file's own comment has named since the page existed. It is a press and not a
        page load because ``repair=True`` writes: a row whose file drifted is re-registered with the new
        measurement, and the previous hash is kept in the row's detail so "the featured image changed
        under us" stays a recoverable fact. Files are never deleted and never moved -- a missing file is
        reported, because a moved folder is not a vanished asset. Scope follows the filter: with a piece
        chosen the press re-measures that piece's rows, which is what the owner is looking at.

        Every read here is a header read plus a hash of bytes already on this disk. :func:`measure`
        opens no codec and needs no Pillow, and no press on this page reaches a model or a network.
        """
        item_id = str(request.form.get("item", "")).strip()
        back = {"item": item_id} if item_id else {}
        copy, refused = backup_or_refuse(
            "media", "studio_media", "before-panel-media-verify", **back
        )
        if refused is not None:
            return refused
        try:
            data = media_library.verify(
                repo().conn, item_id=item_id, settings=settings, repair=True
            )
        except (media_library.LibraryError, OSError) as exc:
            log(
                "media",
                status="verify-failed",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                item_id=item_id,
                backup=copy.name,
            )
            return redirect(
                flash_url("studio_media", f"The re-check could not run: {exc}", "error", **back)
            )
        counts = {str(code): int(n) for code, n in dict(data.get("counts") or {}).items() if n}
        findings = [str(row.get("code")) for row in list(data.get("findings") or [])]
        log(
            "media",
            status="verified",
            detail=f"{data['checked']} row(s) re-measured, {data.get('repaired', 0)} corrected"
                   + (": " + ", ".join(f"{code}={n}" for code, n in sorted(counts.items())) if counts else ""),
            item_id=item_id,
            backup=copy.name,
            repaired=int(data.get("repaired") or 0),
        )
        return redirect(
            flash_url(
                "studio_media",
                f"Re-measured {data['checked']} row(s) against {data['media_root']}:"
                f" {data.get('repaired', 0)} corrected."
                + (
                    " Findings " + ", ".join(f"{code}={n}" for code, n in sorted(counts.items()))
                    + "." if counts else ""
                )
                + (
                    " Every row's file exists, measures the same size and stays inside the media root."
                    if not findings
                    else " A row is corrected only where the file disagreed with it; nothing was deleted,"
                    " moved or re-drawn."
                )
                + f" Backup first: {copy.name}",
                "warn" if findings else "ok",
                **back,
            )
        )

    # -- the video presses (#69d) ---------------------------------------
    #
    # Since #104 the projects table has carried a "Next" column whose text was a command -- ``video.py
    # storyboard --project vid_…`` -- and nothing else on the page could move a project. The three POSTs
    # below are that column as a button. Each one calls what its command calls
    # (:func:`lexbrief.video.studio.open_project`, :func:`~lexbrief.video.studio.storyboard_stage`,
    # :func:`~lexbrief.video.studio.run`) with the command's own defaults, and takes its backup on the
    # command's schedule: the command checks the row exists *before* it copies, so a press on a project
    # that was never opened spends nothing, and a press that is allowed to proceed copies before it knows
    # whether the board will turn out blocked. ``run`` is the queued one, because it is the only press on
    # this page that can reach a browser, an encoder and a file several hundred megabytes long; the other
    # two are arithmetic over stored rows and answer inside the request.

    @app.post("/studio/video/open")
    def studio_video_open() -> Response:
        """Open one piece's project row: ``scripts\\video.cmd open --item … --apply``.

        Four choices are the command's rather than the panel's. The row is written by
        :func:`lexbrief.video.studio.open_project`, so an unknown format is refused with the module's own
        sentence instead of silently becoming the default. The piece has to exist, which is checked before
        the copy -- the one place this page is deliberately cheaper than the command, which finds out the
        expensive way. A verified backup goes first, because a second press on an existing row still
        re-stamps ``updated_at``: ``open_project`` has no unchanged branch to skip, unlike the SEO record
        above it. And the form carries no title and no length, because the module takes the title from the
        stored article and the seconds from the format, and a box that pre-empted either would put the
        panel's opinion about the piece into the project that records it.
        """
        item_id = str(request.form.get("item", "")).strip()
        if not item_id or ContentStore(repo().conn).get(item_id) is None:
            return redirect(
                flash_url(
                    "studio_video",
                    f"No content item {item_id or '(none chosen)'} — no project was opened.",
                    "error",
                )
            )
        fmt = str(request.form.get("format", "")).strip()
        copy, refused = backup_or_refuse(
            "video", "studio_video", "before-panel-video-open", item=item_id
        )
        if refused is not None:
            return refused
        try:
            report = video_studio.open_project(
                repo().conn, item_id, template=fmt, apply=True
            )
        except (video_studio.VideoStudioError, OSError, ValueError) as exc:
            log(
                "video",
                status="open-refused",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                item_id=item_id,
                backup=copy.name,
            )
            return redirect(
                flash_url(
                    "studio_video",
                    f"The engine refused to open a project for {item_id}: {exc}",
                    "error",
                    item=item_id,
                )
            )
        spec = dict(report.get("format") or {})
        changed = [str(name) for name in list(report.get("changed") or [])]
        log(
            "video",
            status=f"project-{report.get('action')}",
            detail=f"{item_id}: video project {report.get('action')} "
                   f"({report.get('project_id')}, {report.get('template')},"
                   f" {report.get('target_seconds')}s)"
                   + (f" — changed {', '.join(changed)}" if changed else ""),
            item_id=item_id,
            project_id=str(report.get("project_id") or ""),
            backup=copy.name,
        )
        return redirect(
            flash_url(
                "studio_video",
                f"{report.get('project_id')}: project {report.get('action')} for {item_id} —"
                f" {spec.get('label') or report.get('template')},"
                f" {report.get('aspect')}, {report.get('target_seconds'):g}s target."
                + (
                    f" The row was already there and {' '.join(changed)} moved."
                    if report.get("action") == "updated"
                    else " Nothing to draw yet: the next step is the storyboard, and the row beneath"
                    " this message offers it."
                    if report.get("action") == "created"
                    else " Re-read as it stands; the row was already exactly this."
                )
                + f" A film needs the routes named above to be open. Backup first: {copy.name}",
                item=item_id,
            )
        )

    @app.post("/studio/video/storyboard")
    def studio_video_storyboard() -> Response:
        """Cut one project's stored article into scenes: ``scripts\\video.cmd storyboard --project …``.

        This is the stage the tool probe always reports open -- text, timings and arithmetic, no external
        binary -- so no route gate is consulted here and none is needed. What the page borrows from the
        command is its order: ``video.py`` looks the project up and refuses *before* it copies, so a press
        naming a project that does not exist spends no backup slot, and only after that copy does
        :func:`lexbrief.video.studio.storyboard_stage` decide whether the board is blocked. A blocked
        board still writes the project row (it records the reason), which is why the copy is not refunded
        for it. ``get_project`` answers a row that was never filed with an empty mapping rather than
        ``None``, which is how the CLI tests for one and how this route does.
        """
        project_id = str(request.form.get("project", "")).strip()
        found = video_studio.get_project(repo().conn, project_id) if project_id else None
        if not found:
            return redirect(
                flash_url(
                    "studio_video",
                    f"No video project {project_id or '(none chosen)'} — nothing was cut."
                    " Open a project for the piece first.",
                    "error",
                )
            )
        item_id = str(found.get("item_id") or "")
        copy, refused = backup_or_refuse(
            "video", "studio_video", "before-panel-video-storyboard", item=item_id,
            project=project_id,
        )
        if refused is not None:
            return refused
        try:
            report = video_studio.storyboard_stage(
                repo().conn, project_id, settings=settings, apply=True
            )
        except (video_studio.VideoStudioError, OSError, ValueError) as exc:
            log(
                "video",
                status="storyboard-failed",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                project_id=project_id,
                item_id=item_id,
                backup=copy.name,
            )
            return redirect(
                flash_url(
                    "studio_video",
                    f"The storyboard stage could not run: {exc}",
                    "error",
                    item=item_id,
                )
            )
        blocked = str(report.get("blocked") or "")
        log(
            "video",
            status="storyboard-blocked" if blocked else "storyboarded",
            detail=f"{project_id}: {report.get('detail')}",
            project_id=project_id,
            item_id=item_id,
            backup=copy.name,
            scenes=int(report.get("scenes") or 0),
        )
        warnings = [str(line) for line in list(report.get("warnings") or [])]
        return redirect(
            flash_url(
                "studio_video",
                f"{project_id}: "
                + (
                    f"the board is blocked — {blocked}. No scenes were filed and the project row now"
                    f" says so, which is what the copy was for: {copy.name}"
                    if blocked
                    else f"{report.get('scenes')} scene(s) totalling {report.get('seconds'):g}s are"
                    f" stored against {project_id}, with their manifest beside them. Backup first:"
                    f" {copy.name}"
                )
                + (f" The cut warns: {'; '.join(warnings)}." if warnings else ""),
                "warn" if blocked else "ok",
                item=item_id,
            )
        )

    @app.post("/studio/video/run")
    def studio_video_run() -> Response:
        """Run a project's next stage(s): ``scripts\\video.cmd run --project … --apply``.

        Queued, because this is the only press on the page that can reach a browser and an encoder: the
        frames stage starts headless Chromium per scene and assemble would run FFmpeg over a cut of
        ninety seconds, all of it while an owner watches a request that has to answer. One job at a time
        is the queue's rule, not this route's, and it is the right one for a machine with 8 GB.

        Two reads happen before the queue is touched, and both are the command's own. The project has to
        exist -- the CLI checks that first and returns without a copy, so the press does the same. Then
        :func:`lexbrief.video.studio.plan_run` answers, stage by stage, what this machine can do, and
        every stage that answers ``can: False`` stops the press with the probe's own sentence and its own
        install hint: no job, no backup, no frame, no process. That is the honest refusal the video page
        exists to make -- a shut route is a state with a reason, and an owner who presses run on a laptop
        with no FFmpeg should be told that in FFmpeg's words rather than watch a job list that stops
        itself. What the plan *cannot* decide is the memory floor and a frame that fails to draw; those
        stay the run's own answers and arrive on the job page.
        """
        project_id = str(request.form.get("project", "")).strip()
        found = video_studio.get_project(repo().conn, project_id) if project_id else None
        if not found:
            return redirect(
                flash_url(
                    "studio_video",
                    f"No video project {project_id or '(none chosen)'} — nothing was queued.",
                    "error",
                )
            )
        item_id = str(found.get("item_id") or "")
        stages = tuple(
            part.strip().lower()
            for part in str(request.form.get("stages", "")).split(",")
            if part.strip()
        )
        try:
            plan = video_studio.plan_run(
                repo().conn, project_id, settings=settings, stages=stages
            )
        except (video_studio.VideoStudioError, OSError, ValueError) as exc:
            log(
                "video",
                status="run-refused",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                project_id=project_id,
                item_id=item_id,
            )
            return redirect(
                flash_url(
                    "studio_video",
                    f"The engine will not run {project_id}: {exc}",
                    "error",
                    item=item_id,
                )
            )
        shut = [
            dict(step) for step in list(plan.get("stages") or []) if step.get("can") is False
        ]
        if shut:
            log(
                "video",
                status="run-refused",
                detail=f"{project_id}: {'/'.join(str(s.get('stage')) for s in shut)} closed — "
                       + "; ".join(
                           f"{s.get('stage')}: {s.get('reason') or s.get('owner_step')}" for s in shut
                       )[:380],
                project_id=project_id,
                item_id=item_id,
            )
            lead = (
                f"{project_id}: not queued, because this machine cannot finish the job. "
                "Nothing was spent: no job, no backup, no frame drawn, no process started. "
            )
            reasons = " ".join(
                f"{step.get('stage')} — {step.get('reason') or 'the tool probe says no'}."
                for step in shut
            )
            hints = " ".join(str(step.get("owner_step") or "") for step in shut).strip()
            # ``flash_message`` cuts at FLASH_MESSAGE_LIMIT, and a cut that lands mid-sentence loses the
            # refusal itself. So the panel's own two claims go first, the probe's reason next, and the
            # install hint is the part that is dropped rather than truncated -- dropped rather than
            # shortened, because the tool block above already prints each hint in full.
            return redirect(
                flash_url(
                    "studio_video",
                    lead
                    + reasons
                    + ((" " + hints) if len(lead) + len(reasons) + len(hints) + 1
                       <= FLASH_MESSAGE_LIMIT else ""),
                    "warn",
                    item=item_id,
                )
            )
        wanted = tuple(str(step.get("stage")) for step in list(plan.get("stages") or []))
        actor = g.session.admin_id
        source = request.remote_addr or ""

        def work(current: Any, job: Any) -> dict[str, Any]:
            job.progress(f"backing up before {', '.join(wanted)}")
            copy = backup_database(settings, reason="before-panel-video-run")
            job.progress(f"{copy.name} verified; running {', '.join(wanted)}")
            report = video_studio.run(
                current.conn,
                project_id,
                settings=settings,
                stages=wanted,
                apply=True,
                # The command hands the run the machine's measured answers rather than letting each
                # stage probe again, and the encoder seam is the tool module's own -- the same
                # ``_encoder_runner`` in scripts/video.py, and for the same reason: nothing in the
                # panel composes a process of its own.
                capabilities=video_tools.capabilities(settings, conn=current.conn),
                runner=_video_runner() if "assemble" in wanted else None,
            )
            stopped = str(report.get("stopped_at") or "")
            steps = [str(step.get("stage")) for step in list(report.get("stages") or [])]
            append_action(
                settings,
                "video",
                actor=actor,
                status="run-stopped" if stopped else "run",
                detail=f"{project_id}: {', '.join(steps)} walked from the panel"
                       + (
                           f", stopped at {stopped}" if stopped
                           else f" — {str(report.get('film') or 'no film yet')}"
                       ),
                remote_addr=source,
                project_id=project_id,
                item_id=item_id,
                backup=copy.name,
            )
            return {
                "project_id": project_id,
                "item_id": item_id,
                "stopped_at": stopped,
                "film": str(report.get("film") or ""),
                "backup": copy.name,
                "summary": (
                    f"{', '.join(steps)} · stopped at {stopped}" if stopped
                    else f"{', '.join(steps)} · {report.get('film') or 'no film'}"
                ),
                "lines": video_studio.render_markdown(report).splitlines(),
                "back": "studio_video",
                "back_label": "Back to the video engine",
            }

        return start_job(
            "video-run",
            f"Run the {', '.join(wanted)} stage(s) of {project_id}",
            work,
            fallback="studio_video",
        )

    @app.get("/studio/video")
    def studio_video() -> str:
        return render_template(
            "studio_video.html",
            **page_context("Video engine", "studio"),
            **_video_page(repo().conn, settings, request.args.get("item", "").strip()),
        )

    @app.get("/studio/analytics")
    def studio_analytics() -> str:
        return render_template(
            "studio_analytics.html",
            **page_context("Analytics", "studio"),
            **_analytics_page(
                repo().conn, settings, request.args.get("proposal", "").strip()
            ),
        )

    # -- the learner's queue: one press per verdict ---------------------------------
    #
    # Phase 7 wrote the diff ledger and the three verbs that answer it, then left all of them on a
    # command line: ``analytics.cmd diffs`` reads the queue and ``approve`` / ``reject`` / ``reverse``
    # answer it. The presses call those same functions, and follow the CLI's *order* as well as its
    # calls -- which is the one place in this studio where the panel is not allowed to be cheaper than
    # the console. ``analytics_cli._cmd_decide`` tests the name, looks the id up in the ledger, and only
    # then takes its verified backup, so an unsigned press and a made-up diff cost nothing *because the
    # command already refuses them before it spends*. ``/studio/seo`` and ``/studio/media`` each keep one
    # deliberate difference of that kind; this page keeps none, and says so on itself.

    def analytics_decide(verdict: str) -> Response:
        """Answer one diff: ``scripts\\analytics.cmd <verdict> prp_… --actor <name> --apply``.

        :func:`lexbrief.analytics.learning.decide_many` is the only writer, called with a single id even
        though it loops, so the page reads the same ``results`` / ``failed`` / ``stopped_early`` shape the
        CLI prints and a refusal arrives as the module's sentence rather than a paraphrase of one. What
        each verdict writes differs, and the flash says which: ``approve`` puts the field through
        :func:`lexbrief.content.profiles.set_fields` -- the only path in this codebase that can make a
        voice live -- and marks the memory rows the diff rested on; ``reject`` changes the proposal's
        status and nothing else, leaving the feedback it read still unread; ``reverse`` restores the
        row's own ``from_value`` rather than recomputing, so a reversal six months from now puts back the
        number the profile held then even if the registry's defaults have moved. No verdict touches
        ``content_items`` or ``content_versions``: an approval changes the next brief the generator is
        asked for, never an article somebody already agreed to.

        **One row per press, and that is a rule rather than a shortcut.** The CLI's ``--all`` has no
        button here: approving every waiting diff in a breath is not a decision anybody made, which is the
        same reasoning that keeps ``seo.cmd build --write`` a sweep, and ``reverse --all`` is refused by
        the command outright because putting every field back at once is a profile reset. The actor is the
        signed-in name, so :func:`~lexbrief.analytics.learning.require_human` is the wall a scheduled task
        would hit if it ever held a cookie -- ``learning-agent``, ``system`` and the rest of
        ``AUTOMATION_ACTORS`` are refused by the module, not by anything written here.
        """
        proposal_id = str(request.form.get("proposal", "")).strip()
        reason = str(request.form.get("reason", "")).strip()
        try:
            who = learning.require_human(g.session.admin_id, action=verdict)
        except learning.LearningError as exc:
            log("analytics", status=f"{verdict}-refused", detail=f"actor: {exc}"[:400],
                proposal_id=proposal_id)
            return redirect(flash_url("studio_analytics", f"{verdict} refused: {exc}", "error"))
        if not proposal_id:
            return redirect(
                flash_url(
                    "studio_analytics",
                    "No diff named — nothing was decided, no id was looked up and no backup was taken.",
                    "error",
                )
            )
        ledger = _reading(
            lambda: learning.diffs(repo().conn, limit=learning.ALL_ROWS), "profile diff ledger"
        )
        if not ledger["ok"]:
            return redirect(
                flash_url("studio_analytics", f"The ledger could not be read: {ledger['error']}",
                          "error", proposal=proposal_id)
            )
        known = {str(row.get("proposal_id")) for row in list(ledger["data"] or [])}
        if proposal_id not in known:
            log("analytics", status=f"{verdict}-refused",
                detail=f"{proposal_id}: no such diff in the ledger — refused before any copy",
                proposal_id=proposal_id)
            return redirect(
                flash_url(
                    "studio_analytics",
                    f"No diff {proposal_id} in this profile's ledger — nothing was decided and no backup"
                    " was taken. analytics.cmd diffs lists the ids that are.",
                    "error",
                )
            )
        copy, refused = backup_or_refuse(
            "analytics", "studio_analytics", f"before-panel-analytics-{verdict}",
            proposal_id=proposal_id, proposal=proposal_id,
        )
        if refused is not None:
            return refused
        try:
            outcome = learning.decide_many(
                repo().conn, [proposal_id], verdict, actor=who, reason=reason
            )
        except (learning.LearningError, ContentError, OSError, ValueError) as exc:
            log("analytics", status=f"{verdict}-error",
                detail=f"{proposal_id}: {type(exc).__name__}: {exc}"[:380],
                proposal_id=proposal_id, backup=copy.name)
            return redirect(
                flash_url(
                    "studio_analytics",
                    f"{proposal_id}: {verdict} did not run — {type(exc).__name__}: {exc} The copy below"
                    f" was taken before the module answered: {copy.name}",
                    "warn",
                    proposal=proposal_id,
                )
            )
        if outcome["failed"]:
            failure = dict(outcome["failed"][0])
            log("analytics", status=f"{verdict}-refused",
                detail=f"{proposal_id} [{failure.get('kind')}]: {failure.get('error')}"[:400],
                proposal_id=proposal_id, backup=copy.name)
            # The #69d lesson, applied forward: the panel's claim first and the module's sentence next,
            # so a cut at FLASH_MESSAGE_LIMIT loses the trailing note rather than the refusal.
            message = (
                f"{proposal_id}: {verdict} refused — {failure.get('error') or failure.get('kind')}"
            )
            tail = (
                f" Nothing was written by this press; the copy spent before the module answered is"
                f" {copy.name}."
            )
            return redirect(
                flash_url(
                    "studio_analytics",
                    message + (tail if len(message) + len(tail) <= FLASH_MESSAGE_LIMIT else ""),
                    "warn",
                    proposal=proposal_id,
                )
            )
        entry = dict(outcome["results"][0])
        applied = dict(entry.get("applied") or {})
        field = str(entry.get("field") or "")
        label = str(entry.get("label") or field)
        unit = str(entry.get("unit") or "")
        was = _diff_band(dict(applied.get("before") or {}).get(field), unit)
        now = _diff_band(dict(applied.get("after") or {}).get(field), unit)
        moved = sorted(str(name) for name in list(applied.get("changed") or []))
        marked = int(entry.get("feedback_marked") or 0)
        if verdict == "reject":
            body = (
                f"{label} stays exactly as the profile has it: the diff's status is the only write, and"
                " the feedback it rested on is left unapplied, because it still is."
            )
        elif verdict == "approve":
            body = (
                f"{label} is now {now} in the house profile"
                + (f" (it was {was})" if moved else
                   " — the profile already held that band, so the row records a decision and no number"
                   " moved")
                + (f"; {marked} memory row(s) marked as acted on" if marked else "")
            )
        else:
            body = (
                f"{label} went back from {was} to {now}, read off this row's own ``from_value`` rather"
                " than recomputed from today's defaults"
            )
        log("analytics", status=verdict,
            detail=f"{proposal_id}: {field} {verdict} by {who}: {reason or '(no reason given)'}"[:400],
            proposal_id=proposal_id, field=field,
            batch_id=str(dict(entry.get("row") or {}).get("batch") or ""), backup=copy.name)
        lead = f"{proposal_id}: {verdict} by {who} — "
        spent = f" Backup first: {copy.name}."
        short = {
            "approve": f"{label} is now {now} in the house profile.",
            "reject": f"{label} is unchanged; the status row is the only write.",
            "reverse": f"{label} is back at {now}.",
        }[verdict]
        message = lead + body + spent
        if len(message) > FLASH_MESSAGE_LIMIT:
            message = lead + short + spent
        return redirect(flash_url("studio_analytics", message, "ok", proposal=proposal_id))

    @app.post("/studio/analytics/approve")
    def studio_analytics_approve() -> Response:
        """Approve one diff, and make the profile say it."""
        return analytics_decide("approve")

    @app.post("/studio/analytics/reject")
    def studio_analytics_reject() -> Response:
        """Refuse one diff, and change nothing else."""
        return analytics_decide("reject")

    @app.post("/studio/analytics/reverse")
    def studio_analytics_reverse() -> Response:
        """Put one field back to the number the profile held before it was approved."""
        return analytics_decide("reverse")

    # -- #69f: the two presses on the recovery card ----------------------------------
    #
    # The card that prints ``never drilled`` and ``behind live`` could only name the two commands that
    # change either -- ``scripts\restore.cmd drill`` and ``ensure --apply`` -- which left the morning
    # screen asking an owner to open a console on the day the answer is needed. These presses make the
    # same module calls the verbs make, with the verbs' own defaults, so a page and a console cannot
    # disagree about whether a restore path works or whether a copy is due.
    #
    # **Neither takes a verified backup first, and that is the module's rule rather than the panel
    # softening it.** ``drill`` rebuilds a copy into a temporary file, opens it through the app and
    # reads the live database read-only for the delta: it writes no row anywhere, so there is nothing a
    # copy would protect. ``ensure --apply`` *is* the copy, so a backup before it would spend two rotation
    # slots to make one file. #69e's parity rule is "the press costs exactly what the command costs";
    # applied to these two the command costs nothing, and so does the press. What the drill does write --
    # ``data\backups\last_drill.txt`` -- is the record the card reads back, so a press cannot claim a
    # clean restore that the screen then contradicts.
    #
    # **Both answer with a flash, not a job page.** Measured on this install's 35 MiB database: a drill
    # 0.94 s, and 1.16 s with a 296,672-byte ``-wal`` still beside the live file; an ``ensure`` that finds
    # a copy due 0.41 s, one that finds none 0.00 s. The video run press is queued because an encode
    # outlasts a request; these finish before their own redirect would have been fetched, and a job row
    # for a press that took no row, no frame and no process would record nothing.

    def restore_home() -> str:
        """Where a recovery press goes back to, out of :data:`RESTORE_PAGES` and nowhere else."""
        return RESTORE_PAGES.get(str(request.form.get("page") or "").strip(), "dashboard")

    @app.post("/restore/drill")
    def restore_drill() -> Response:
        """Walk the restore path against a copy: ``scripts\\restore.cmd drill``.

        :func:`lexbrief.restore.rehearse` with no ``source``, which is the verb's default and therefore
        the same rule a plain restore uses: the newest copy under rotation, and the newest file in
        ``data\\backups`` if nothing is. The press cannot name another copy -- ``drill --from`` is typed,
        and a made-up file name is a refusal the card would have to render rather than a button.

        What the answer is made of, in the order the flash prints it: the panel's claim first, then the
        two counts the app read out of the rebuilt file, then the row difference against live. The full
        per-table numbers go in the drill record, and the card prints them from there on the next load,
        so a ``FLASH_MESSAGE_LIMIT`` cut can only lose the tail (#69d's lesson).
        """
        home = restore_home()
        try:
            report = restore.rehearse(settings)
        except (OSError, sqlite3.Error) as exc:
            log("restore", status="drill-error",
                detail=f"the drill could not run: {type(exc).__name__}: {exc}"[:400])
            return redirect(
                flash_url(
                    home,
                    f"The drill could not run: {type(exc).__name__}: {exc}. The live database was not "
                    "replaced and the drill record was not rewritten.",
                    "error",
                )
            )
        rebuilt = dict(report.get("rebuilt") or {})
        source = Path(str(report.get("source") or ""))
        reads = dict(report.get("app_reads") or {})
        deltas = dict(report.get("deltas") or {})
        behind = -sum(int(v) for v in deltas.values() if isinstance(v, int) and v < 0)
        if not report["ok"]:
            refusals = "; ".join(str(line) for line in list(report.get("refusals") or []))
            log("restore", status="drill-refused",
                detail=f"{source.name or 'no copy'}: {refusals or 'the module gave no reason'}"[:400],
                copy=source.name, record=str(report.get("record") or ""))
            return redirect(
                flash_url(
                    home,
                    "The drill did not reach the end of the path, so nothing is proven restorable, and "
                    "no row of the live database changed. Why: "
                    + (refusals or "the module refused without a reason")[:200],
                    "warn",
                )
            )
        log("restore", status="drill",
            detail=f"{source.name}: rebuilt {rebuilt.get('tables', '?')} tables, quick_check "
                   f"{rebuilt.get('integrity') or 'unanswered'}; the app read "
                   f"{', '.join(f'{k}={v}' for k, v in reads.items()) or 'nothing'}; {behind} row(s)"
                   " behind live",
            copy=source.name, record=str(report.get("record") or ""))
        lead = f"Drilled {source.name}: "
        body = (
            "it restores, opens through the app and answers"
            + (f" ({', '.join(f'{k} = {v}' for k, v in reads.items())})" if reads else "")
            + ". The live database was untouched; the card re-reads this drill from its own record."
        )
        tail = f" It is {behind} row(s) behind live."
        short = f"{rebuilt.get('tables', '?')} tables restored and read."
        message = lead + body + (tail if len(lead) + len(body) + len(tail) <= FLASH_MESSAGE_LIMIT else "")
        if len(message) > FLASH_MESSAGE_LIMIT:
            message = lead + short
        return redirect(flash_url(home, message, "ok"))

    @app.post("/restore/ensure")
    def restore_ensure() -> Response:
        """Take a copy if the newest one has fallen behind: ``scripts\\restore.cmd ensure --apply``.

        :func:`lexbrief.backup.backup_if_stale` at the module's own ``STALE_AFTER_HOURS``, which is what
        the command defaults to and what the card prints as the allowance. The press takes no typed
        number: an owner who wants a different threshold has ``--max-age-hours``, and a form field here
        would be a second place to decide what "stale" means. The reason recorded in
        ``data\\backups\\last_backup.txt`` is ``panel <name>``, the same shape :func:`backup_now` writes,
        so the file says which press made the copy.

        Three of the report's answers are refusals that the note explains -- no live database, no room
        on the volume, and a copy that did not pass its own ``quick_check`` and was deleted rather than
        rotated in. All three leave the live file alone, and all three arrive as ``ok: False``, so the
        level is one rule rather than a guess about which sentence is worst.
        """
        home = restore_home()
        actor = g.session.admin_id
        try:
            report = backup_if_stale(settings, reason=f"panel {actor}", apply=True)
        except (OSError, sqlite3.Error) as exc:
            log("restore", status="ensure-error",
                detail=f"the stale-copy check could not run: {type(exc).__name__}: {exc}"[:400])
            return redirect(
                flash_url(
                    home,
                    f"The stale-copy check could not run: {type(exc).__name__}: {exc}. Nothing was "
                    "written to the backup folder.",
                    "error",
                )
            )
        newest = str(report.get("newest") or "")
        taken = str(report.get("taken") or "")
        note = str(report.get("note") or "")
        try:
            age = int(report.get("age_seconds", -1))
        except (TypeError, ValueError):
            age = -1
        if taken:
            target = Path(taken)
            # ``age_seconds`` is the *previous* newest copy's age, and ``-1`` is the report's sentinel
            # for there not being one, which reads as ``unknown`` and would make the sentence below
            # untrue. Both cases are the module's own fields, so the clause simply asks one of them.
            why = (
                f"the newest copy had been {_human_age(age)} old against the "
                f"{report.get('max_age_hours', 0):g} h allowance"
                if age >= 0
                else "the folder held no copy of this database at all"
            )
            log("restore", status="ensure", detail=f"{note} — {why}", copy=target.name, newest=newest)
            return redirect(
                flash_url(
                    home,
                    f"{target.name} written, and it opens ({report.get('verified') or 'unchecked'}), "
                    f"because {why}. The card's gap line re-reads itself from the folder.",
                    "ok",
                )
            )
        if not report["ok"]:
            log("restore", status="ensure-refused", detail=note or "no note", newest=newest)
            return redirect(
                flash_url(
                    home,
                    "No copy was taken. " + (note or "the module gave no reason"),
                    "error",
                )
            )
        log("restore", status="ensure-none-due",
            detail=f"{note}; nothing was written", newest=newest)
        return redirect(
            flash_url(
                home,
                f"Nothing was due, so nothing was written: {note}",
                "ok",
            )
        )

    @app.get("/studio/media/file/<asset_id>")
    def studio_media_file(asset_id: str) -> Response:
        """One stored card, for the media page.

        The URL carries a key into ``media_assets``, not a path, so nothing is composed from the
        request: the row says where the file is, and the library's own two rules -- inside
        ``media_root``, an image extension -- decide whether it can be shown. The older
        ``/media/instagram/`` route takes a filename and needed a traversal guard because of it;
        this route has no filename to guard, which is the reason it is written this way.
        """
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", asset_id):
            abort(404)
        asset = _reading(
            lambda: media_library.get_asset(repo().conn, asset_id), "asset lookup"
        )
        if not asset["ok"] or not asset["data"]:
            abort(404)
        path = Path(str(asset["data"].get("path") or ""))
        suffix = path.suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            abort(404)
        if not media_library.inside_media_root(path, settings):
            abort(404)
        if not path.is_file():
            abort(404)
        return send_file(path)

    @app.post("/studio/media/open-folder")
    def studio_media_open() -> Response:
        """Open one piece's media folder -- the same Explorer hand the social pages offer."""
        item_id = request.form.get("item", "").strip()[:80]
        if not item_id:
            return redirect(flash_url("studio_media", "No piece named.", "error"))
        directory = media_library.item_directory(item_id, settings)
        # The record used to be written here before the folder was looked at, which is how the other
        # three callers ended up describing a window that had not opened. (#69g: same line, honest status.)
        return open_folder(
            directory,
            "studio_media",
            action="studio",
            audit={"item_id": item_id},
            item=item_id,
        )

    # -- providers, policy ---------------------------------------------
    #
    # Phase 1 built the provider registry and the zero-cost policy as code, and both have been read
    # from a command line every day since. Neither had a screen: :meth:`ProviderRegistry.panel_view`
    # and :func:`lexbrief.policy.report` were both written for a page that was never made, and the
    # closest the panel came to either was the ``provider_state`` badge on a media row — a state copied
    # onto a picture, not the ledger it came from. These two routes render those returns unchanged, and
    # the POSTs underneath them run the same writes ``scripts\providers.cmd`` runs in the same order —
    # back up, sync the declared catalogue, probe, store what was measured. No control here invents a
    # state: a route nobody has probed stays "not checked" and reads that way on the page.

    @app.get("/providers")
    def providers_page() -> str:
        return render_template(
            "providers.html",
            **page_context("Providers", "providers"),
            **_providers_page(repo().conn, settings),
        )

    @app.post("/providers/sync")
    def providers_sync() -> Response:
        """Make ``providers`` match the declared catalogue — the bookkeeping half of the CLI.

        :meth:`ProviderRegistry.sync` deliberately writes nothing for a row whose declaration has
        not changed, so pressing this twice in a row leaves ``updated_at`` alone. That column is what
        :meth:`lexbrief.ai.gateway.ModelGateway._refresh_stale_state` ages a latch against; a sync
        that re-stamped it once per press would keep a refusal permanently fresh.
        """
        copy, refused = backup_or_refuse("providers", "providers_page", "before-panel-provider-sync")
        if refused is not None:
            return refused
        try:
            report = ProviderRegistry(repo().conn).sync()
        except Exception as exc:  # noqa: BLE001 - a failed sync is reported, not rendered as zero
            return redirect(
                flash_url(
                    "providers_page",
                    f"Sync failed: {type(exc).__name__}: {exc}",
                    "error",
                )
            )
        created = int(report.get("created") or 0)
        updated = int(report.get("updated") or 0)
        undeclared = [str(name) for name in list(report.get("undeclared") or [])]
        log(
            "providers",
            status="synced",
            detail=f"catalogue synced from the panel: {created} added, {updated} changed"
                   + (f", undeclared {', '.join(undeclared)}" if undeclared else ""),
        )
        return redirect(
            flash_url(
                "providers_page",
                f"Catalogue synced: {created} row(s) added, {updated} declaration(s) changed."
                " A sync records what is declared — it probes nothing and changes no state. Press"
                " Re-check for that. Backup taken first: " + copy.name,
                "warn" if undeclared else "ok",
            )
        )

    @app.post("/providers/check")
    def providers_check() -> Response:
        """Re-probe every declared route and store what the probes answer.

        Queued as a job because a sweep is not one quick look: it asks the local model server
        (a loopback request with a four-second timeout), reads free RAM, searches for a Chromium
        build, and — only with ``remote`` ticked — fetches each declared public Space with an
        eight-second timeout apiece. A Space that is rebuilding sits on that whole window, and a
        request an owner watches for twenty seconds reads as a panel that has been lost.

        ``remote`` is off by default: without the tick no socket opens beyond this machine, which
        is the sentence the CLI prints and this control keeps.
        """
        remote = request.form.get("remote") is not None
        actor = g.session.admin_id
        source = request.remote_addr or ""

        def work(current: Any, job: Any) -> dict[str, Any]:
            backup_database(settings, reason="before-panel-provider-check")
            registry = ProviderRegistry(current.conn)
            sync = registry.sync()
            environment = provider_checks.ProbeEnvironment.for_settings(settings)
            results = provider_checks.check_all(
                provider_catalogue.CATALOGUE, environment, allow_network=remote
            )
            stored = registry.apply_checks(results)
            tally: dict[str, int] = {}
            for result in results:
                tally[result.state] = tally.get(result.state, 0) + 1
            lines = [
                f"{result.provider_id}: {result.state} — {result.detail}" for result in results
            ]
            lines.append(
                "no request left this machine"
                if not remote
                else "the declared public Spaces were asked whether they are running"
            )
            append_action(
                settings,
                "providers",
                actor=actor,
                status="checked",
                detail=f"{stored} provider(s) re-probed from the panel: "
                       + " · ".join(f"{count} {state}" for state, count in sorted(tally.items())),
                remote_addr=source,
            )
            return {
                "checked": stored,
                "by_state": tally,
                "remote": remote,
                "sync": sync,
                "back": "providers_page",
                "back_label": "Back to providers",
                "summary": " · ".join(
                    f"{count} {state}" for state, count in sorted(tally.items())
                ),
                "lines": lines,
            }

        return start_job(
            "provider-check",
            "Re-check every provider route",
            work,
            fallback="providers_page",
        )

    @app.get("/policy")
    def policy_page() -> str:
        return render_template(
            "policy.html",
            **page_context("Cost and network policy", "policy"),
            **_policy_page(),
        )

    # -- jobs, log, media ----------------------------------------------

    @app.get("/jobs/<job_id>")
    def job_detail(job_id: str) -> str:
        job = jobs.get(job_id)
        if job is None:
            abort(404)
        return render_template(
            "job.html",
            **page_context("Job", "job"),
            job=job,
        )

    @app.get("/log")
    def action_log() -> str:
        return render_template(
            "log.html",
            **page_context("Action log", "log"),
            actions=read_actions(settings, limit=200),
        )

    @app.get("/media/instagram/<path:filename>")
    def media(filename: str) -> Response:
        root = (Path(settings.social_root) / "instagram").resolve()
        target = (root / filename).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            abort(404)
        if target.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            abort(404)
        return send_file(target)

    # -- MohithBrief Studio (Phase 1): pages and JSON API on the same guard --
    from lexbrief.studio.api import studio_api_bp
    from lexbrief.studio.web import studio_bp

    app.register_blueprint(studio_bp)
    app.register_blueprint(studio_api_bp)

    return app


def _social_todo(settings: Settings) -> dict[str, Any]:
    """Actionable social packs for the morning dashboard.

    Keep incomplete Instagram packs visible as work still needing attention.
    YouTube readiness describes local files, not recording/upload status.
    Only local metadata is read; no model, network or image loading occurs.
    """
    instagram_to_post: list[dict[str, Any]] = []
    for pack in instagram.list_packs(settings):
        if pack.get("posted"):
            continue
        chosen = bool((pack.get("chosen") or {}).get("image"))
        ready = chosen and bool(pack.get("ready_exists"))
        state = "ready to post" if ready else (
            "rebuild folder" if chosen else (
                "images failed" if pack.get("status") == "image_failed" else "choose an image"
            )
        )
        parts = str(pack.get("pack_id") or "").split("/")
        instagram_to_post.append(
            {
                "pack_id": pack.get("pack_id") or "",
                "brief_id": parts[0] if parts else "",
                "pack_stamp": parts[1] if len(parts) > 1 else "",
                "headline": pack.get("headline") or pack.get("brief_id") or "Instagram pack",
                "created_at": pack.get("created_at") or "",
                "ready": ready,
                "state": state,
            }
        )
    youtube_ready: list[dict[str, Any]] = []
    youtube_incomplete_count = 0
    for pack in youtube.list_youtube_packs(settings):
        if not pack.get("ready_exists"):
            youtube_incomplete_count += 1
            continue
        youtube_ready.append(
            {
                "pack_name": pack.get("pack_name") or "",
                "week": pack.get("week") or pack.get("pack_name") or "YouTube pack",
                "created_at": pack.get("created_at") or "",
                "brief_count": len(pack.get("source_brief_ids") or []),
            }
        )
    return {
        "instagram_to_post": instagram_to_post,
        "instagram_ready_count": sum(pack["ready"] for pack in instagram_to_post),
        "youtube_ready": youtube_ready,
        "youtube_incomplete_count": youtube_incomplete_count,
    }


def _distribution_summary(conn: Any) -> dict[str, Any] | None:
    """The two facts the morning check needs from Phase 6: is anything held, and what is out.

    Read from :func:`lexbrief.distribute.controls.state` and :func:`lexbrief.distribute.store.counts`
    rather than restated here, and wrapped in a guard the other dashboard sources do not need: the
    dashboard is the page an owner opens first, and a distribution table that has somehow not migrated
    must not blank it. The Channels page shows the full picture either way.
    """
    try:
        state = controls.state(conn)
        counts = ledger_store.counts(conn)
    except Exception:  # noqa: BLE001 - see the docstring: a missing table is not a blank dashboard
        return None
    return {
        "paused": bool(state["paused"]),
        "reason": str(state.get("reason") or ""),
        "actor": str(state.get("actor") or ""),
        "changed_at": str(state.get("changed_at") or ""),
        "held": [
            name
            for name, values in dict(state.get("platforms") or {}).items()
            if dict(values or {}).get("paused")
        ],
        "automatic": list(state.get("automatic_platforms") or []),
        "out": int(counts.get("out") or 0),
        "waiting": int(counts.get("held") or 0),
        "failed": int(counts.get("failed") or 0),
        "total": int(counts.get("total") or 0),
    }


def _latest_run(settings: Settings) -> dict[str, Any] | None:
    path = (settings.reports_root / "journalist" / "latest.json").resolve()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return {
        "status": payload.get("status"),
        "started_at": payload.get("started_at"),
        "finished_at": payload.get("finished_at"),
        "exit_code": payload.get("exit_code"),
    }


# -- studio readers ---------------------------------------------------
#
# The five studios Phases 2-7 built are reached through their own modules rather than through
# SQL written here: panel.py has not run a query of its own in its whole history, and the
# moment it does, the panel and the CLI can disagree about what a number means. Each reading
# comes back wrapped by :func:`_reading` for the same reason ``_distribution_summary`` returns
# ``None`` instead of raising -- this is the screen an owner reads *before* deciding, and a
# page that blanks is worth less than a page that names what it could not read.

#: The ledger statuses that mean "stated as fact, not backed" -- imported rather than re-spelled, so
#: the card's weak count and :meth:`~lexbrief.evidence.ledger.EvidenceLedger.weak_claims` cannot
#: disagree. They did once: this tuple held ``outdated`` and the method's filter did not, so a piece
#: could report two weak claims above a table of one.
LEDGER_WEAK = WEAK_STATUSES
#: Every status the ledger can hold, in the order a reviewer should read them.
LEDGER_STATUSES = (
    "verified",
    "partially_verified",
    "unverified",
    "conflicting",
    "requires_human_review",
    "outdated",
)
#: The tool probes inside :func:`lexbrief.video.tools.capabilities`' report. That dict carries
#: more than tools -- ``routes``, ``missing``, ``registry`` and six scalars sit beside them -- so
#: the page picks its rows by name. Iterating the whole thing put a "tool" called ``routes`` on
#: the screen and raised on the first non-mapping value it tried to spread into a row.
VIDEO_TOOLS = ("ffmpeg", "piper", "whisper", "graphics")

#: What each status means, shortened from the module docstring of :mod:`lexbrief.evidence.ledger`
#: to the one sentence an owner needs while deciding. The full text lives there and is the
#: authority; this is the same rule shown where the decision is made, so a press on
#: ``requires_human_review`` is made against the meaning the ledger attaches to it.
CLAIM_STATUS_GUIDE = {
    "verified": "A supporting link whose words are verbatim in a stored source, and nothing contradicts it.",
    "partially_verified": "Something supports it and the support is imperfect — a near-verbatim quote, one party of a title.",
    "unverified": "No citation is linked, or nothing was checked. Where every claim starts.",
    "conflicting": "The ledger holds a supporting and a contradicting link; settling it is a human decision.",
    "outdated": "Marked because the material is old. Nothing here decides that on its own.",
    "requires_human_review": "A legal identifier could not be found in the sources, or the owner put it on hold.",
}

# The picker has to offer exactly what the ledger accepts, and the guide has to cover every one of
# them: an owner pressing a status the ledger would refuse is a bug, and a status with no sentence
# beside it is a decision made blind. Both fail at import rather than on the page.
assert set(LEDGER_STATUSES) == set(CLAIM_STATUSES), "the panel's status list is not the ledger's"
assert set(CLAIM_STATUS_GUIDE) == set(CLAIM_STATUSES), "every claim status needs a meaning"
#: Weak is everything that is not verified -- not "everything this file remembers seeing". If the
#: ledger ever gains a status, the page's count grows with it or this import fails.
assert set(LEDGER_WEAK) == set(CLAIM_STATUSES) - {STATUS_VERIFIED}, (
    "the panel's weak tally is not the ledger's weak filter"
)


def _reading(fn: Any, label: str) -> dict[str, Any]:
    """Call one read-only studio function and keep the outcome on the page either way."""
    try:
        return {"ok": True, "error": "", "data": fn()}
    except Exception as exc:  # noqa: BLE001 - a studio page is a viewer, not a gate
        return {"ok": False, "error": f"{label}: {type(exc).__name__}: {exc}", "data": {}}


def _diff_band(pair: object, unit: str = "") -> str:
    """A proposal's band as one reads it: ``[6, 12]`` is "6-12 words", ``[30, 30]`` is "30 words".

    Display formatting only. The learner's own :func:`lexbrief.analytics.learning._span` makes the same
    two choices for the same reason -- a range whose ends meet is a number, not a typographical error --
    and this copy exists so the panel does not reach into a private function of another module. It
    decides nothing about what a band *means*: every value it prints came out of
    :func:`~lexbrief.analytics.learning.decide` or :func:`~lexbrief.analytics.learning.diffs`.
    """
    try:
        values = [int(value) for value in list(pair or [])]  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return str(pair or "—")
    if not values:
        return "—"
    text = str(values[0]) if len(set(values)) == 1 else "-".join(str(value) for value in values)
    return f"{text} {unit}".strip()


def _badge(value: object) -> str:
    """The panel's colour for a state word, so five modules' vocabularies read as one page.

    Unknown words get ``warn`` rather than ``ok``: a state this build has not met is a thing to
    look at, and colouring it green is how a dashboard stops being trusted.
    """
    word = str(value or "").strip().lower()
    if word in {
        "verified", "clean", "ready", "ok", "passed", "pass", "published", "done",
        "complete", "available", "yes", "true", "resumed", "marked", "opened",
    }:
        return "ok"
    if word in {
        "conflicting", "failed", "error", "blocked", "unavailable", "missing",
        "broken", "abandoned", "danger", "never_drilled",
    }:
        return "danger"
    if word in {"", "-", "none", "no data", "not_connected", "unmeasured", "unknown", "absent"}:
        return "pending"
    return "warn"


def _human_size(value: object) -> str:
    """Bytes in the unit a folder list would use; anything unreadable says so."""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "unknown"
    if number < 0:
        return "unknown"
    for unit, scale in (("GB", 1024**3), ("MB", 1024**2), ("kB", 1024)):
        if number >= scale:
            return f"{number / scale:.1f} {unit}"
    return f"{int(number)} B"


def _human_age(value: object) -> str:
    """Seconds as the span an owner thinks in, with ``unknown`` kept honest.

    ``restore.describe`` reports ``-1`` when the live file or a copy is missing; turning that
    into ``0 min`` would be the one answer in this panel that reads as good news and is not.
    """
    try:
        seconds = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "unknown"
    if seconds < 0:
        return "unknown"
    if seconds < 90:
        return f"{int(round(seconds))} s"
    if seconds < 90 * 60:
        return f"{seconds / 60:.0f} min"
    if seconds < 48 * 3600:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} days"


def _moment(value: object) -> str:
    """An ISO stamp shortened the way every existing table on this panel does it."""
    text = str(value or "").strip()
    if not text:
        return "—"
    return text[:16].replace("T", " ")


def _studio_hub(conn: Any, settings: Settings, wanted: str = "") -> dict[str, Any]:
    """The five surfaces, each cut to the numbers that say whether there is anything to open.

    Nothing here is computed from a rule the owning module does not already have: every fact is
    the return value of the same call the CLI prints. The hub pays for five module reads so an
    owner can decide which page is worth a click, which is why each card shows the *count* and
    not the table.

    ``wanted`` turns the hub into the move card for one piece as well: :func:`_move_card` reads the
    lifecycle's own edges for it. That is the only reason the hub takes an argument at all, and it
    is why the redirect after every press comes back here -- the page a move belongs on.
    """
    ledger = EvidenceLedger(conn)
    totals = _reading(ledger.counts, "evidence ledger")
    claims = dict(totals["data"] or {}) if totals["ok"] else {}
    seo = _reading(
        lambda: seo_studio.summary(conn, base_url=credentials.public_base(), limit=3),
        "seo studio",
    )
    media = _reading(lambda: media_library.summary(conn, settings=settings), "media library")
    video = _reading(lambda: video_studio.status(conn, settings=settings), "video engine")
    analytics = _reading(lambda: analytics_store.counts(conn), "analytics store")
    health = _reading(lambda: source_health.stored(conn), "source health")
    learner = _reading(lambda: learning.summary(conn), "editorial learner")
    backups = _reading(lambda: restore.describe(settings), "backup folder")
    drill = _reading(lambda: restore.last_drill(settings), "restore drill")
    stale = _reading(lambda: backup_if_stale(settings, apply=False), "stale-copy check")
    store = ContentStore(conn)
    pipeline = _reading(store.counts, "content items")
    picker = _reading(lambda: store.list_items(limit=40), "content picker")
    seo_data = dict(seo["data"] or {}) if seo["ok"] else {}
    media_data = dict(media["data"] or {}) if media["ok"] else {}
    video_data = dict(video["data"] or {}) if video["ok"] else {}
    analytics_data = dict(analytics["data"] or {}) if analytics["ok"] else {}
    health_data = dict(health["data"] or {}) if health["ok"] else {}
    learner_data = dict(learner["data"] or {}) if learner["ok"] else {}
    routes = dict(video_data.get("routes") or {})
    available_routes = sum(1 for value in routes.values() if value)
    cards = [
        {
            "name": "Evidence",
            "href": url_for("studio_evidence"),
            "state": "ok" if sum(claims.values()) else "warn",
            "facts": [
                ("claims", sum(int(n) for n in claims.values()) if totals["ok"] else "?"),
                ("verified", int(claims.get("verified", 0))),
                ("weak", sum(int(claims.get(s, 0)) for s in LEDGER_WEAK)),
            ],
            "note": "What the ledger holds per piece, and the claims an approval answers for.",
            "error": totals["error"],
        },
        {
            "name": "SEO",
            "href": url_for("studio_seo"),
            "state": "ok" if seo_data.get("records") else "warn",
            "facts": [
                ("records", int(seo_data.get("records", 0) or 0)),
                ("average", seo_data.get("score_average", "?")),
                (
                    "blockers",
                    int(((seo_data.get("findings") or {}).get("blockers")) or 0),
                ),
            ],
            "note": "Deterministic on-page findings. Demand and rank stay unconnected, and say so.",
            "error": seo["error"],
        },
        {
            "name": "Media",
            "href": url_for("studio_media"),
            "state": "ok" if media_data.get("assets") else "warn",
            "facts": [
                ("assets", int(media_data.get("assets", 0) or 0)),
                ("selected", int(media_data.get("selected", 0) or 0)),
                ("rights to review", int(media_data.get("needs_rights_review_count", 0) or 0)),
            ],
            "note": "Cards drawn on this machine, their licence rows and the local renderer.",
            "error": media["error"],
        },
        {
            "name": "Video",
            "href": url_for("studio_video"),
            "state": "ok" if video_data.get("count") else "warn",
            "facts": [
                ("projects", int(video_data.get("count", 0) or 0)),
                ("routes ready", f"{available_routes}/{len(routes)}"),
                ("cost", video_data.get("cost_inr", 0)),
            ],
            "note": "Tool detection and storyboards. A render is only offered when the binary is found.",
            "error": video["error"],
        },
        {
            "name": "Analytics",
            "href": url_for("studio_analytics"),
            "state": "ok" if analytics_data.get("total") else "warn",
            "facts": [
                ("observations", int(analytics_data.get("total", 0) or 0)),
                ("source checks", int(health_data.get("rows", 0) or 0)),
                ("learner pairs", int(learner_data.get("pairs", 0) or 0)),
            ],
            "note": "Measured numbers only. The learner waits on edited briefs, which is stated on the page.",
            "error": analytics["error"] or health["error"] or learner["error"],
        },
    ]
    # A card whose module raised has already said so in its own slot; the hub adds nothing to it.
    return {
        "cards": cards,
        "claims": claims,
        #: ``counts()`` answers for all seventeen states including the empty ones, which is right for
        #: the API and wrong for a one-line strip: a fresh install would render seventeen zeros and
        #: never say "there is nothing here yet". Only the states that hold something are shown, and
        #: an empty list lets the template print its own emptiness.
        "pipeline": [
            {"state": state, "label": lifecycle.label(state), "count": int(count or 0)}
            for state, count in dict(pipeline["data"] or {}).items()
            if int(count or 0)
        ]
        if pipeline["ok"]
        else [],
        "pipeline_error": pipeline["error"],
        "move": _move_card(store, wanted),
        "pick_items": _picker_rows(picker["data"], wanted) if picker["ok"] else [],
        "pick_error": picker["error"],
        "backup": _restore_card(backups, drill, stale),
        "errors": [
            result["error"]
            for result in (
                seo, media, video, analytics, learner, backups, drill, stale, pipeline, picker
            )
            if result["error"]
        ],
    }


def _picker_rows(rows: Any, wanted: str) -> list[dict[str, Any]]:
    """The list a "choose a piece" card needs: four columns, nothing else.

    ``list_items`` returns whole ``content_items`` rows, which include the body-free but still
    pointless version pointer and the timestamps. Spreading them into the template would invite a
    column nobody asked for; naming the four here is what keeps the strip the width it is.
    """
    out: list[dict[str, Any]] = []
    for row in list(rows or []):
        item = dict(row or {})
        state = str(item.get("state") or "")
        item_id = str(item.get("item_id") or "")
        out.append(
            {
                "item_id": item_id,
                "title": str(item.get("title") or item_id),
                "state": state,
                "label": lifecycle.label(state),
                "domain": str(item.get("domain") or ""),
                "locked": bool(int(item.get("locked") or 0)),
                "protected": lifecycle.is_protected(state),
                "chosen": item_id == wanted,
            }
        )
    return out


def _move_card(store: ContentStore, wanted: str) -> dict[str, Any]:
    """One piece's legitimate next moves, read from the lifecycle rather than drawn here.

    This card is the only place the panel shows the transition table, and it shows it by *calling*
    it: :func:`~lexbrief.content.lifecycle.allowed_next` decides which buttons exist,
    :func:`~lexbrief.content.lifecycle.requires_reason` decides which ones grey out without a
    reason, :func:`~lexbrief.content.lifecycle.is_protected` decides which ones warn. A card that
    could not reach a state would not offer it, and a POST for a state off that list is still
    refused by :meth:`~lexbrief.content.items.ContentStore.transition` -- the page is advice, the
    module is the rule.
    """
    card: dict[str, Any] = {
        "wanted": wanted,
        "found": False,
        "targets": [],
        "history": [],
        "error": "",
    }
    if not wanted:
        return card
    looked = _reading(lambda: store.get(wanted), f"content item {wanted}")
    item = dict(looked["data"] or {})
    card["error"] = looked["error"]
    if not item:
        card["error"] = card["error"] or f"no content item {wanted} in this database"
        return card
    state = str(item.get("state") or "")
    history = _reading(lambda: store.history(wanted), "state history")
    rows = list(reversed(list(history["data"] or [])))
    card.update(
        {
            "found": True,
            "item_id": wanted,
            "title": str(item.get("title") or wanted),
            "brief_id": str(item.get("brief_id") or ""),
            "has_brief": bool(str(item.get("brief_id") or "")),
            "state": state,
            "label": lifecycle.label(state),
            "meaning": lifecycle.meaning(state),
            "locked": bool(int(item.get("locked") or 0)),
            "protected": lifecycle.is_protected(state),
            "terminal": lifecycle.is_terminal(state),
            "targets": [
                {
                    "state": target,
                    "label": lifecycle.label(target),
                    "meaning": lifecycle.meaning(target),
                    "reason": lifecycle.requires_reason(target),
                    "protected": lifecycle.is_protected(target),
                    # The states where a mis-click costs something the owner would have to undo by
                    # hand: one that has a public record behind it, and the three that mean "this is
                    # finished". ``panel.js`` reads ``data-confirm``, so a press needs a second word.
                    "confirm": lifecycle.is_protected(target)
                    or target
                    in (
                        lifecycle.REJECTED,
                        lifecycle.CANCELLED,
                        lifecycle.ARCHIVED,
                        lifecycle.CORRECTION_REQUIRED,
                    ),
                }
                for target in lifecycle.allowed_next(state)
            ],
            "history": _history_rows(rows),
            "history_total": len(rows),
            "history_error": history["error"],
        }
    )
    return card


def _history_rows(rows: Any) -> list[dict[str, Any]]:
    """``content_states`` newest-first, with each state spelled the way the strip spells it.

    The table stores raw state tokens; the panel shows labels everywhere else, so the history
    would be the one place a reader met ``correction_required`` instead of "Correction needed".
    ``lifecycle.label`` passes an unknown token through unchanged rather than hiding it, which is
    the right failure here: a state written by an older build stays visible.
    """
    out: list[dict[str, Any]] = []
    for row in list(rows or []):
        entry = dict(row or {})
        entry["from_label"] = lifecycle.label(str(entry.get("from_state") or ""))
        entry["to_label"] = lifecycle.label(str(entry.get("to_state") or ""))
        out.append(entry)
    return out


def _drill_field(drilled: dict[str, Any], key: str) -> str:
    """One line of the drill record, with the record's ``none`` turned back into nothing.

    :func:`lexbrief.restore._drill_lines` writes ``none`` for a section a drill left empty -- a flat
    key/value file where a missing line and a blank one parse alike, and a word a reader of
    ``last_drill.txt`` can see. The card's guards want the opposite convention: ``missing_tables: none``
    is a clean drill, and printing it under "was missing tables this build later added" says the reverse
    of what it means. So the word is emptied here, once, instead of being tested for in each template.
    """
    value = str(drilled.get(key) or "").strip()
    return "" if value.lower() in {"", "none"} else value


def _restore_card(
    backups: dict[str, Any], drill: dict[str, Any], stale: dict[str, Any]
) -> dict[str, Any]:
    """The three backup facts the morning screen needs, in the shape one card renders.

    ``restore status`` prints the first two: how far behind the live file the copy a plain restore would
    pick has fallen, and whether that path has ever been walked. A file count answers neither, and a
    folder of fourteen copies nobody has opened is the situation #101 was raised to end.

    The third is :func:`lexbrief.backup.backup_if_stale` asked as a dry run -- the same call the
    ``ensure`` press makes, with ``apply`` left off, which is why it belongs here. It reads a folder and
    a volume and writes nothing, so the card can print the module's own verdict on whether a copy is due
    rather than the panel deciding what ``STALE_AFTER_HOURS`` means. ``due_allowance`` and ``due_age`` are
    that report's numbers, not defaults copied into the template.
    """
    described = dict(backups["data"] or {}) if backups["ok"] else {}
    drilled = dict(drill["data"] or {}) if drill["ok"] else {}
    staled = dict(stale["data"] or {}) if stale["ok"] else {}
    newest = dict(described.get("newest_rotating") or {})
    return {
        "available": bool(backups["ok"]),
        "error": backups["error"] or drill["error"],
        "copies": int(described.get("copies", 0) or 0),
        "rotating": int(described.get("rotating", 0) or 0),
        "keep": int(described.get("keep", 0) or 0),
        "bytes": described.get("bytes", -1),
        "picks": described.get("restore_picks", ""),
        "newest_at": newest.get("modified_at", ""),
        "newest_age": newest.get("age_seconds", -1),
        "gap": described.get("gap_seconds", -1),
        "credential": bool(described.get("credential_exists")),
        "drilled": bool(drilled.get("ok")),
        "drilled_at": drilled.get("drilled_at", ""),
        "drilled_age": drilled.get("age_seconds", -1),
        "drilled_source": drilled.get("source", ""),
        "drilled_missing": _drill_field(drilled, "missing_tables"),
        "drilled_reads": _drill_field(drilled, "app_reads"),
        "drilled_deltas": _drill_field(drilled, "deltas_vs_live"),
        "drilled_refusals": _drill_field(drilled, "refusals") or _drill_field(drilled, "reason"),
        "never": bool(backups["ok"] and drill["ok"] and not drilled),
        "due": bool(staled.get("stale")),
        "due_age": staled.get("age_seconds", -1),
        "due_allowance": float(staled.get("max_age_hours", 0) or 0),
        "due_newest": str(staled.get("newest") or ""),
        "due_free": staled.get("free_bytes", -1),
        "due_error": stale["error"] or (
            # A dry run that answered ``ok: False`` is not an emptiness but a refusal with a sentence
            # attached -- no live file, or a volume with no room for a copy. Both are worth printing
            # before an owner presses a button that cannot work, and neither is the panel's to reword.
            str(staled.get("note") or "") if staled and not staled.get("ok") else ""
        ),
    }


def _evidence_page(conn: Any, wanted: str) -> dict[str, Any]:
    """The ledger whole, then one piece's claims, citations and stored verdict.

    Per-item counts come from :meth:`EvidenceLedger.counts`, which is one grouped ``SELECT`` per
    piece over at most sixty pieces. That is deliberate: the alternative is a query written here,
    and the ledger owns the meaning of ``weak``.

    This reader stays write-free after #69b. The page it feeds now carries two presses --
    ``/studio/evidence/verify`` and ``/studio/evidence/claim`` -- and the stored verdict it prints
    is read back from ``latest_report`` rather than rebuilt on load, so opening the page still
    cannot add a row to the audit trail.
    """
    ledger = EvidenceLedger(conn)
    totals = _reading(ledger.counts, "ledger totals")
    listing = _reading(lambda: ContentStore(conn).list_items(limit=60), "content items")
    rows: list[dict[str, Any]] = []
    for item in list(listing["data"] or []) if listing["ok"] else []:
        item_id = str(item.get("item_id") or "")
        per = _reading(lambda: ledger.counts(item_id), f"ledger counts for {item_id}")
        tally = dict(per["data"] or {}) if per["ok"] else {}
        rows.append(
            {
                "item_id": item_id,
                "title": str(item.get("title") or "").strip()
                or str(item.get("brief_id") or "")
                or item_id,
                "state": str(item.get("state") or ""),
                "domain": str(item.get("domain") or ""),
                "brief_id": str(item.get("brief_id") or ""),
                "claims": sum(int(n) for n in tally.values()),
                "weak": sum(int(tally.get(status, 0)) for status in LEDGER_WEAK),
                "error": per["error"],
            }
        )
    chosen = wanted or next((row["item_id"] for row in rows if row["claims"]), "")
    detail: dict[str, Any] = {}
    if chosen:
        detail = {
            "summary": _reading(lambda: ledger.summary(chosen), "ledger summary"),
            "claims": _reading(
                lambda: _claim_rows(ledger.claims_for(chosen)), "ledger claims"
            ),
            "weak": _reading(
                lambda: _claim_rows(ledger.weak_claims(chosen)), "weak claims"
            ),
            "citations": _reading(
                lambda: ledger.citations_for_item(chosen), "ledger citations"
            ),
            # Read back, never recomputed: ``build_report`` is cheap for one piece but it is what
            # the review queue's Verify button *stores*, and a page load that silently wrote a
            # verdict row would make the audit trail a lie.
            "report": _reading(lambda: latest_report(conn, item_id=chosen), "stored report"),
        }
    claims = dict(totals["data"] or {}) if totals["ok"] else {}
    return {
        "totals": totals,
        "statuses": [
            {
                "status": status,
                "count": int(claims.get(status, 0) or 0),
                "of": sum(int(n) for n in claims.values()) or 1,
            }
            for status in LEDGER_STATUSES
            if claims.get(status)
        ],
        #: One row per status the ledger accepts, in reading order, with the sentence that says
        #: what choosing it means. The press offers these and nothing else.
        "status_guide": [
            {"status": status, "meaning": CLAIM_STATUS_GUIDE[status]}
            for status in LEDGER_STATUSES
        ],
        "items": rows,
        "items_error": listing["error"],
        "item": chosen,
        "detail": detail,
    }


def _claim_rows(rows: Any) -> list[dict[str, Any]]:
    """Ledger claim rows plus the one fact the decision form needs: is this already the owner's word?

    Read off the row's own rationale with the ledger's :data:`~lexbrief.evidence.ledger.OWNER_PREFIX`
    rather than by calling :meth:`~lexbrief.evidence.ledger.EvidenceLedger.is_manual`, which issues a
    ``SELECT`` per claim to answer a question the row already carries. The prefix stays the ledger's
    definition, so the page cannot drift from what ``verify_claim`` later decides to skip.
    """
    out: list[dict[str, Any]] = []
    for row in list(rows or []):
        claim = dict(row or {})
        claim["owner_marked"] = str(claim.get("rationale") or "").startswith(OWNER_PREFIX)
        claim["current_status"] = str(claim.get("status") or "")
        out.append(claim)
    return out


def _seo_page(conn: Any, settings: Settings, wanted: str) -> dict[str, Any]:
    """Stored records, near-duplicate pairs, one record with its findings, and the two presses' facts.

    ``ready_route`` is asked of :func:`lexbrief.content.lifecycle.route` here rather than left for
    :func:`lexbrief.seo.studio.mark_ready` to discover, so a button can say which states it will write
    through -- or say there is no forward route at all -- before a click costs a backup. The press still
    runs the same call with the same arguments: this is a preview of the module's answer, not a second
    implementation of it, which is why an empty list renders as a refusal to offer the button.

    Both origins are handed to the template on purpose. ``base_url`` is ``LEXBRIEF_PUBLIC_BASE_URL``,
    which is what the URLs on this page mean; ``feed_url`` is what :attr:`Settings.feed_url` says and
    what ``seo.cmd build --write`` -- and so the Build press -- measures ``canonical_present`` against.
    Showing one and hiding the other would let a reader think a finding came from the value in the footer.
    """
    base_url = credentials.public_base()
    summary = _reading(
        lambda: seo_studio.summary(conn, base_url=base_url, limit=8), "seo summary"
    )
    overlaps = _reading(lambda: seo_studio.overlaps(conn), "seo overlaps")
    empty = {"ok": True, "error": "", "data": None}
    record = _reading(lambda: seo_studio.load(conn, wanted), "seo record") if wanted else empty
    suggestions = (
        _reading(lambda: seo_studio.link_suggestions(conn, wanted), "link suggestions")
        if wanted
        else empty
    )
    piece = _reading(lambda: ContentStore(conn).get(wanted), "content item") if wanted else empty
    state = str((piece["data"] or {}).get("state") or "")
    path = lifecycle.route(state, lifecycle.SEO_READY) if state else None
    return {
        "summary": summary,
        "overlaps": overlaps,
        "record": record,
        "suggestions": suggestions,
        "item": wanted,
        "piece": piece["data"] or {},
        "piece_error": piece["error"],
        "state": state,
        "ready_route": list(path or []),
        "base_url": base_url,
        "feed_url": settings.feed_url,
        "honest_note": seo_studio.HONEST_NOTE,
    }


def _media_page(conn: Any, settings: Settings, wanted: str) -> dict[str, Any]:
    """The asset table, the local renderer's own probe, and the rights rows.

    The summary stays unfiltered when a piece is selected. It describes the library; showing the
    library's totals under a filter would read as though the rest of the assets had gone.
    """
    summary = _reading(lambda: media_library.summary(conn, settings=settings), "media summary")
    assets = _reading(
        lambda: media_library.list_assets(conn, item_id=wanted, limit=40), "media assets"
    )
    probe = _reading(lambda: media_render.probe(settings=settings), "graphics engine")
    return {
        "summary": summary,
        "assets": assets,
        "probe": probe,
        "item": wanted,
        "media_root": str(media_library.media_root(settings)),
    }


def _video_page(conn: Any, settings: Settings, wanted: str = "") -> dict[str, Any]:
    """``video status`` as a page: projects, the tool probe it already ran, and the route gates.

    One call, because :func:`lexbrief.video.studio.status` returns ``tools`` and ``routes`` from
    the same probe. Calling :func:`lexbrief.video.tools.capabilities` a second time would repeat
    a PATH walk per tool, and with ``include_check=True`` it would also create a directory and
    write a probe file -- which is why that flag stays off everywhere in this file.

    ``wanted`` filters the project list the same way it filters the other studio pages, through the
    module's own ``item_id`` argument rather than a comprehension here. The summary above the table
    stays unfiltered for the same reason the media library's does.
    """
    status = _reading(
        lambda: video_studio.status(conn, item_id=wanted, settings=settings), "video status"
    )
    data = dict(status["data"] or {}) if status["ok"] else {}
    #: ``status()`` nests the whole :func:`lexbrief.video.tools.capabilities` report under
    #: ``tools``, so ``routes``, ``missing``, ``can_render`` and the rest are read from there, with
    #: a top-level fallback in case the wrapper ever flattens them.
    probes = dict(data.get("tools") or {})
    routes = dict(data.get("routes") or probes.get("routes") or {})
    registry = dict(probes.get("registry") or data.get("registry") or {})
    missing = [
        dict(row)
        for row in list(probes.get("missing") or data.get("missing") or [])
        if isinstance(row, dict)
    ]
    #: Route name -> the probe's own sentence about why it is shut. Showing the measured reason
    #: (and the measured install hint) is the point: a closed route is a state, not a failure.
    gaps = {str(row.get("route")): row for row in missing}
    return {
        "status": status,
        "projects": list(data.get("projects") or []),
        "count": int(data.get("count", 0) or 0),
        "tools": [
            {
                "name": name,
                **dict(probes[name]),
                "registry": dict(
                    registry.get(str(probes[name].get("provider_id") or name)) or {}
                ),
            }
            for name in VIDEO_TOOLS
            if isinstance(probes.get(name), dict)
        ],
        "routes": [
            {
                "name": name,
                "open": bool(value),
                "why": ""
                if value
                else str(
                    gaps.get(name, {}).get("reason")
                    or f"{name} needs a tool this machine has not found"
                ),
                "how": str(gaps.get(name, {}).get("setup_hint") or ""),
                "tool": str(gaps.get(name, {}).get("tool") or ""),
            }
            for name, value in routes.items()
        ],
        "can_render": bool(probes.get("can_render", data.get("can_render"))),
        "encoder": str(probes.get("encoder") or data.get("encoder") or ""),
        "hardware_encode": bool(probes.get("hardware_encode")),
        "installed_by_this_platform": bool(probes.get("installed_by_this_platform")),
        "missing": missing,
        "checked_at": str(probes.get("checked_at") or ""),
        "cost_inr": data.get("cost_inr", probes.get("cost_inr", 0)),
        "made_at": data.get("made_at", ""),
        "item": wanted,
        # The shapes a project can be opened in, straight from the module that budgets them: the page
        # offers the vocabulary its own press will accept, which is the rule the claim form follows.
        "formats": [dict(spec) for spec in video_storyboard.formats()],
        "default_format": video_storyboard.DEFAULT_FORMAT,
        "stages": list(video_studio.STAGES),
    }


def _video_runner() -> Any:
    """The panel's only process seam: the video tool module's own command runner.

    The same two lines as ``_encoder_runner`` in ``scripts\\video.py``, for the same reason -- nothing in
    this file composes a command or spawns a process. :func:`lexbrief.video.tools.run_command` returns
    ``(exit code, stdout, stderr)`` even when the binary will not start, so a broken install reaches the
    project row as an observation instead of an exception, and the panel never has to catch one.
    """

    def run(argv: Any, timeout: float) -> tuple[int, str, str]:
        return video_tools.run_command(argv, timeout=timeout)

    return run


def _analytics_page(conn: Any, settings: Settings, proposal: str = "") -> dict[str, Any]:
    """Every Phase 7 number the CLI can print, with the emptiness labelled rather than hidden.

    On this install all of it reads zero, because nothing has been imported and no brief has been
    edited: the page has to be honest about that, since it is the same page that will hold the
    real rows later. Each block states its own way in.
    """
    counts = _reading(lambda: analytics_store.counts(conn), "analytics store")
    coverage = _reading(lambda: analytics_store.coverage(conn), "coverage")
    health = _reading(lambda: source_health.stored(conn), "source health")
    latest = _reading(lambda: source_health.latest(conn), "source health rows")
    search = _reading(lambda: searchconsole.summary(conn, settings=settings), "search console")
    learner = _reading(lambda: learning.summary(conn), "editorial learner")
    filed = _reading(lambda: analytics_reports.list_reports(conn, limit=10), "filed reports")
    platforms = [
        {"platform": name, **dict(values or {})}
        for name, values in dict(coverage["data"] or {}).items()
    ] if coverage["ok"] else []
    #: ``coverage()`` lists every channel even when none of them has a row, so "is this page empty"
    #: cannot be answered by whether the table rendered. It is answered by whether any channel holds
    #: an observation -- which is the difference between a platform that reports nothing and a page
    #: with nothing to say.
    reported = any(int(row.get("rows") or 0) for row in platforms)
    sources = [
        {"source": name, **dict(values or {})}
        for name, values in dict(latest["data"] or {}).items()
    ] if latest["ok"] else []
    #: The queue the owner is being asked to answer. ``diffs`` already puts each row back together --
    #: its band, its arithmetic, its evidence -- so the page renders ``diff_lines`` and writes no
    #: comparison of its own. A second read follows each approved row: ``applied_since`` is the
    #: module's own answer to "is this still the change the house is running", and it is the only
    #: thing that decides whether the *reverse* button may appear.
    listed = _reading(lambda: learning.diffs(conn, limit=ANALYTICS_DIFF_ROWS), "profile diffs")
    rows: list[dict[str, Any]] = []
    gate_error = ""
    for held in list(listed["data"] or []) if listed["ok"] else []:
        row = dict(held)
        row["lines"] = learning.diff_lines(row)
        row["later"] = []
        if str(row.get("status")) == "approved":
            asked = _reading(
                lambda row=row: learning.applied_since(
                    conn,
                    profile_id=str(row.get("profile_id") or ""),
                    field=str(row.get("field") or ""),
                    row=row,
                ),
                "reverse gate",
            )
            if not asked["ok"]:
                gate_error = asked["error"]
            row["later"] = [dict(other) for other in list(asked["data"] or [])]
        rows.append(row)
    return {
        "counts": counts,
        "platforms": platforms,
        "reported": reported,
        "coverage_error": coverage["error"],
        "health": health,
        "sources": sources,
        "sources_error": latest["error"],
        "search": search,
        "learner": learner,
        "reports": filed,
        "diffs": rows,
        "diffs_error": listed["error"] or gate_error,
        "diff_total": int((learner["data"] or {}).get("proposals") or 0),
        "focus": proposal,
    }


def _providers_page(conn: Any, settings: Settings) -> dict[str, Any]:
    """The catalogue as the registry reads it, plus the calls that earned those states.

    Every fact is a return value from :class:`~lexbrief.providers.registry.ProviderRegistry`, not a
    query written here — the same rule the studio readers follow, and for the same reason: the moment
    the panel decides what ``deferred`` means, the panel and ``scripts\\providers.cmd`` can disagree
    about a number an owner is about to act on.
    """
    registry = ProviderRegistry(conn)
    groups = _reading(registry.panel_view, "provider registry")
    summary = _reading(registry.summary, "provider summary")
    calls = _reading(lambda: registry.calls(limit=25), "provider calls")
    problems = _reading(provider_catalogue.validate, "provider catalogue")
    listed = list(groups["data"] or []) if groups["ok"] else []
    rows = [row for group in listed for row in list(group.get("providers") or [])]
    totals = dict(summary["data"] or {}) if summary["ok"] else {}
    by_state = dict(totals.get("by_state") or {})
    return {
        "groups": listed,
        "rows": rows,
        "empty": not rows,
        "error": groups["error"] or summary["error"],
        "totals": totals,
        "by_state": by_state,
        "usable": sum(int(row.get("usable") or 0) for row in rows),
        "manual": sum(1 for row in rows if row.get("manual_only")),
        "never_checked": [
            str(row.get("provider_id")) for row in rows
            if row.get("state") == provider_catalogue.UNCHECKED
        ],
        "declared": len(provider_catalogue.CATALOGUE),
        "remote_providers": sorted(
            {spec.provider_id for spec in provider_catalogue.CATALOGUE if spec.remote}
        ),
        "calls": calls,
        "call_total": sum(int(n) for n in dict(totals.get("calls") or {}).values()),
        "problems": list(problems["data"] or []) if problems["ok"] else [],
        "budget_inr": policy.BUDGET_INR,
        "min_free_mb": int(settings.min_free_ram_mb),
    }


def _policy_page() -> dict[str, Any]:
    """:func:`lexbrief.policy.report` rendered as it returns: rules, not settings.

    ``flags_editable`` comes back ``False`` from the module, and this page prints that rather than
    hiding it. The flags are the policy; a control that changed them would be a way to spend money,
    which is the one thing Phase 1 was written to make impossible.
    """
    report = _reading(policy.report, "policy report")
    data = dict(report["data"] or {}) if report["ok"] else {}
    return {
        "report": report,
        "budget_inr": data.get("budget_inr", policy.BUDGET_INR),
        "flags": dict(data.get("flags") or {}),
        "flags_editable": bool(data.get("flags_editable")),
        "capabilities": list(data.get("capabilities") or []),
        "blocked": list(data.get("blocked_hosts") or []),
        "manual": list(data.get("manual_only_providers") or []),
        "outcome": str(data.get("outcome_when_unavailable") or ""),
        "loopback": sorted(policy.LOCAL_HOSTS),
        "billing_markers": sorted(policy.BILLING_MARKERS),
    }


def _dashboard_restore(settings: Settings) -> dict[str, Any]:
    """The morning screen's backup card, built the same way the studio hub builds its own.

    Including the dry-run :func:`~lexbrief.backup.backup_if_stale` read, which is what lets the card say
    whether a copy is *due* in the module's own terms and the ``ensure`` press sit next to it.
    """
    return _restore_card(
        _reading(lambda: restore.describe(settings), "backup folder"),
        _reading(lambda: restore.last_drill(settings), "restore drill"),
        _reading(lambda: backup_if_stale(settings, apply=False), "stale-copy check"),
    )


def serve(settings: Settings, *, port: int | None = None) -> None:
    """Run the panel on 127.0.0.1 only. The browser is not opened here."""
    if auth.load_credentials(settings) is None:
        problem = auth.credential_problem(settings)
        if problem:
            raise SystemExit(
                f"no usable admin: {auth.credentials_path(settings)} exists but {problem}. "
                "Repair that file instead of running setup, which replaces the "
                "authenticator secret stored in it."
            )
        raise SystemExit(
            "no admin configured; run: scripts\\admin.cmd setup"
        )
    app = create_app(settings)
    app.run(
        host="127.0.0.1",
        port=port or settings.admin_port,
        debug=False,
        use_reloader=False,
        threaded=True,
    )
