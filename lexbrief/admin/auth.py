"""Single super-admin authentication for the local panel.

Nothing here is exposed to the network: the panel binds 127.0.0.1. Credentials
live in ``data/admin/admin.json`` and contain a PBKDF2-SHA256 password hash plus an
optional TOTP secret. "Live" is the strong part of that sentence, and on Windows it
does not come from a mode bit: the file is written through
:mod:`lexbrief.privatefile`, which tightens its NTFS access control list to the current
account and reports what it managed.

Sessions are server-side and held in memory, so stopping the panel invalidates
every login. A session is bound to the client address, expires after 30 minutes
of inactivity and after 8 hours in total. Five failed logins lock the account
for 15 minutes; the lock survives a panel restart.

Because the lock is a wall-clock span, a machine whose clock jumps can store a
wait that no honest clock could still be holding -- this host has been corrected
after drifting by days. Such a record is ignored rather than enforced, so a
skew fix can never turn into an unreachable panel, and the login page says what
time the machine believes it is: TOTP is clock-derived, so a wrong clock makes
every correct authenticator code look wrong.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lexbrief import privatefile
from lexbrief.config import Settings

PBKDF2_ITERATIONS = 600_000
MIN_PASSWORD_LENGTH = 12
MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
# A lockout is a span of wall-clock seconds, so it only means something while
# the clock is steady. Any stored wait longer than twice the lock cannot have
# been produced by these failures -- it is the residue of a clock jump -- so it
# is ignored rather than honoured, and a lock this long can never be a real one.
LOCK_CEILING_SECONDS = LOCK_SECONDS * 2
SESSION_IDLE_SECONDS = 30 * 60
SESSION_MAX_SECONDS = 8 * 60 * 60
TOTP_STEP = 30
TOTP_DIGITS = 6


class AuthError(RuntimeError):
    """Authentication cannot proceed."""


class LockedOut(AuthError):
    """Too many failed attempts; the account is temporarily locked."""

    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        super().__init__(f"locked for another {max(1, seconds // 60)} minute(s)")


class ReplayedCode(AuthError):
    """A code this machine already accepted, offered again inside its own step.

    It says so rather than answering "invalid credentials" for the same reason the
    clock warning does: a generic refusal sends the owner to a password reset, and the
    password was never the problem. Only a code that passed the password check can get
    here, so the message confirms that a code was once correct -- not that one is
    correct now.
    """

    def __init__(self) -> None:
        super().__init__(
            "that authenticator code was already accepted on this machine; "
            "wait for a new one and sign in again"
        )


# -- password hashing -------------------------------------------------------


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations, salt_b64, digest_b64 = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# -- TOTP (RFC 6238) --------------------------------------------------------


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code(secret: str, *, at: float | None = None, step: int = TOTP_STEP) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    counter = int((time.time() if at is None else at) // step)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10**TOTP_DIGITS)).zfill(TOTP_DIGITS)


def totp_step(
    secret: str, code: str, *, at: float | None = None, window: int = 1
) -> int | None:
    """Which RFC 6238 counter this code answers to, or ``None`` for none of them.

    Returning the step rather than a bool is what makes :func:`verify_totp` able to
    refuse a *replay*, which section 5.2 of the RFC asks for and a plain comparison
    cannot provide: within the accepted window the same six digits stay valid for up to
    ninety seconds, and "the code was right" is not the same fact as "this code has not
    been used yet".
    """
    cleaned = str(code).strip().replace(" ", "")
    if not cleaned.isdigit() or len(cleaned) != TOTP_DIGITS:
        return None
    now = time.time() if at is None else at
    for offset in range(-window, window + 1):
        try:
            expected = totp_code(secret, at=now + offset * TOTP_STEP)
        except (ValueError, TypeError):
            return None
        if hmac.compare_digest(expected, cleaned):
            return int((now + offset * TOTP_STEP) // TOTP_STEP)
    return None


def verify_totp(secret: str, code: str, *, at: float | None = None, window: int = 1) -> bool:
    code = str(code).strip().replace(" ", "")
    if not code.isdigit() or len(code) != TOTP_DIGITS:
        return False
    return totp_step(secret, code, at=at, window=window) is not None


def provisioning_uri(secret: str, admin_id: str, issuer: str = "LexBrief Admin") -> str:
    from urllib.parse import quote

    label = quote(f"{issuer}:{admin_id}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP}"
    )


# -- credential file --------------------------------------------------------


def _admin_root(settings: Settings) -> Path:
    return Path(settings.admin_root)


def credentials_path(settings: Settings) -> Path:
    return _admin_root(settings) / "admin.json"


def _write_private(path: Path, payload: dict[str, Any]) -> None:
    # One owner-only write path for the whole platform, because the mode bit this
    # used to set does nothing on Windows: ``admin.json`` is the only copy of the
    # authenticator secret, so "protected" has to mean an access control list.
    privatefile.write_private_json(path, payload)


def load_credentials(settings: Settings) -> dict[str, Any] | None:
    try:
        payload = json.loads(credentials_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    # ``create_admin`` refuses an id of spaces, so one on disk is damage rather
    # than a credential: the login form strips what it is given, and an id that
    # strips to nothing can never be typed. The same rule is what
    # :func:`credential_problem` reports, so the two cannot disagree.
    if not isinstance(payload, dict) or not str(payload.get("admin_id") or "").strip():
        return None
    if not str(payload.get("password_hash") or "").startswith("pbkdf2_sha256$"):
        return None
    return payload


def credential_problem(settings: Settings) -> str:
    """Why ``admin.json`` exists but cannot be used, or ``""`` when it can.

    :func:`load_credentials` answers one question -- "give me usable credentials"
    -- and a damaged file answers it with ``None``, exactly like an absent one.
    Recovery needs the difference, because the advice that follows "no admin is
    configured" is ``setup``, and ``setup`` replaces the file: it would discard the
    only stored TOTP secret while trying to repair a login. Nothing here quotes the
    file's contents, so a problem string is safe to print and to log.
    """
    path = credentials_path(settings)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        return "it is not UTF-8 text"
    except OSError as exc:
        return f"it cannot be read ({exc.strerror or type(exc).__name__})"
    try:
        payload = json.loads(raw)
    except ValueError:
        return "it is not valid JSON"
    if not isinstance(payload, dict):
        return f"it holds a JSON {type(payload).__name__}, not an object"
    if not str(payload.get("admin_id") or "").strip():
        return "it names no admin id"
    if not str(payload.get("password_hash") or "").startswith("pbkdf2_sha256$"):
        return "it holds no PBKDF2-SHA256 password hash"
    return ""


def create_admin(
    settings: Settings,
    admin_id: str,
    password: str,
    *,
    totp_secret: str = "",
) -> dict[str, Any]:
    admin_id = admin_id.strip()
    if not admin_id or len(admin_id) > 64 or any(ch.isspace() for ch in admin_id):
        raise AuthError("the admin id must be 1-64 characters without spaces")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload = {
        "admin_id": admin_id,
        "password_hash": hash_password(password),
        "totp_secret": totp_secret,
        "created_at": now,
        "updated_at": now,
    }
    _write_private(credentials_path(settings), payload)
    clear_failures(settings)
    return payload


def set_password(settings: Settings, password: str) -> dict[str, Any]:
    payload = load_credentials(settings)
    if payload is None:
        problem = credential_problem(settings)
        if problem:
            raise AuthError(
                "the admin credential file exists but "
                f"{problem}; repairing it is a file operation, not a password reset"
            )
        raise AuthError("no admin is configured; run 'admin setup' first")
    payload["password_hash"] = hash_password(password)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _write_private(credentials_path(settings), payload)
    clear_failures(settings)
    return payload


# -- lockout ----------------------------------------------------------------


def _state_path(settings: Settings) -> Path:
    return _admin_root(settings) / "login_state.json"


def _load_state(settings: Settings) -> dict[str, Any]:
    """The lockout record, or a clean slate.

    A state file that cannot be read -- truncated, hand-edited, a field of the
    wrong type -- is treated as no record. Refusing to parse it would raise on
    the login page itself, which is how a broken counter becomes an
    unreachable panel.
    """
    try:
        payload = json.loads(_state_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"failures": 0, "locked_until": 0.0}
    if not isinstance(payload, dict):
        return {"failures": 0, "locked_until": 0.0}
    try:
        failures = max(0, int(payload.get("failures") or 0))
        locked_until = float(payload.get("locked_until") or 0.0)
    except (TypeError, ValueError, OverflowError):
        return {"failures": 0, "locked_until": 0.0}
    if not math.isfinite(locked_until):
        return {"failures": 0, "locked_until": 0.0}
    return {"failures": failures, "locked_until": locked_until}


def lock_status(settings: Settings) -> dict[str, int]:
    """How long the account is genuinely locked, plus any wait dismissed.

    ``remaining`` is the honourable lockout, never more than :data:`LOCK_SECONDS`.
    ``discarded`` is the positive number of seconds a stored record asked for
    when the clock could not still be holding it there. The record is left on
    disk on purpose: the login page keeps reporting the moved clock until the
    next failure or a password reset overwrites it, and ignoring the value
    already neutralises it.
    """
    state = _load_state(settings)
    stored = int(state["locked_until"] - time.time())
    if stored > LOCK_CEILING_SECONDS:
        return {"remaining": 0, "discarded": stored}
    return {"remaining": min(max(0, stored), LOCK_SECONDS), "discarded": 0}


def lock_remaining(settings: Settings) -> int:
    return lock_status(settings)["remaining"]


def machine_clock() -> str:
    """What this machine believes the time is, as the login page prints it.

    TOTP is derived from wall-clock time, so a skewed clock makes every correct
    authenticator code wrong. The panel cannot fix the clock, but naming its
    reading turns "my code is refused" into something the owner can act on.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _totp_path(settings: Settings) -> Path:
    return _admin_root(settings) / "totp_seen.json"


def last_totp_step(settings: Settings) -> int | None:
    """The counter the last accepted code answered to, or ``None`` when there is no record.

    A missing, unreadable or malformed file is no record rather than a locked door. This
    is the rule the lockout ceiling learned in task #48: a broken anti-abuse counter must
    never be the thing that makes the panel unreachable, and here it would be the only
    way in.
    """
    try:
        payload = json.loads(_totp_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    try:
        return int(payload.get("step"))
    except (TypeError, ValueError, OverflowError):
        return None


def record_totp_step(settings: Settings, step: int) -> None:
    _write_private(
        _totp_path(settings),
        {
            "step": int(step),
            "seen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )


def register_failure(settings: Settings) -> int:
    """Record a failed login and return the lock duration in seconds (0 if open).

    A wait longer than the lock itself came from a clock jump rather than from
    these attempts, so it does not count as a live lock: the new failure is
    tallied against a fresh total instead of being swallowed by a number that
    was never about this password.
    """
    state = _load_state(settings)
    now = time.time()
    stored = int(state["locked_until"] - now)
    if 0 < stored <= LOCK_CEILING_SECONDS:
        return min(stored, LOCK_SECONDS)
    failures = state["failures"] + 1
    locked_until = now + LOCK_SECONDS if failures >= MAX_FAILURES else 0.0
    _write_private(
        _state_path(settings),
        {
            "failures": failures if locked_until == 0 else 0,
            "locked_until": locked_until,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )
    return LOCK_SECONDS if locked_until else 0


def clear_failures(settings: Settings) -> None:
    path = _state_path(settings)
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def authenticate(
    settings: Settings, admin_id: str, password: str, code: str = ""
) -> str:
    """Return the configured admin id or raise :class:`AuthError`.

    The same generic message is used for a wrong id and a wrong password so the
    form cannot be used to confirm which part was wrong.
    """
    remaining = lock_remaining(settings)
    if remaining:
        raise LockedOut(remaining)
    payload = load_credentials(settings)
    if payload is None:
        problem = credential_problem(settings)
        if problem:
            raise AuthError(
                "the admin credential file exists but "
                f"{problem}; do not run setup, which would replace the authenticator "
                "secret stored in it"
            )
        raise AuthError("no admin is configured; run 'admin setup' first")
    id_ok = hmac.compare_digest(str(payload["admin_id"]), admin_id.strip())
    password_ok = verify_password(password, str(payload["password_hash"]))
    totp_secret = str(payload.get("totp_secret") or "")
    step: int | None = None
    if totp_secret:
        step = totp_step(totp_secret, code)
    totp_ok = step is not None if totp_secret else True
    if not (id_ok and password_ok and totp_ok):
        locked_for = register_failure(settings)
        if locked_for:
            raise LockedOut(locked_for)
        raise AuthError("invalid credentials")
    if step is not None:
        # The password was right, so a code this machine has already taken is a replay
        # rather than a wrong answer: refused, and not tallied against the lockout.
        if last_totp_step(settings) == step:
            raise ReplayedCode()
        record_totp_step(settings, step)
    clear_failures(settings)
    return str(payload["admin_id"])


def totp_enabled(settings: Settings) -> bool:
    payload = load_credentials(settings)
    return bool(payload and payload.get("totp_secret"))


# -- server-side sessions ---------------------------------------------------


@dataclass
class Session:
    token: str
    admin_id: str
    csrf: str
    remote_addr: str
    created: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)

    def expired(self, *, idle: int = SESSION_IDLE_SECONDS, total: int = SESSION_MAX_SECONDS) -> bool:
        now = time.time()
        return now - self.last_seen > idle or now - self.created > total


class SessionStore:
    """In-memory sessions. Restarting the panel logs everyone out."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def create(self, admin_id: str, remote_addr: str) -> Session:
        self.prune()
        session = Session(
            token=secrets.token_urlsafe(32),
            admin_id=admin_id,
            csrf=secrets.token_urlsafe(32),
            remote_addr=remote_addr,
        )
        self._sessions[session.token] = session
        return session

    def get(self, token: str | None, remote_addr: str) -> Session | None:
        if not token:
            return None
        session = self._sessions.get(token)
        if session is None:
            return None
        if session.remote_addr != remote_addr or session.expired():
            self._sessions.pop(token, None)
            return None
        session.last_seen = time.time()
        return session

    def destroy(self, token: str | None) -> None:
        if token:
            self._sessions.pop(token, None)

    def prune(self) -> None:
        for token in [k for k, s in self._sessions.items() if s.expired()]:
            self._sessions.pop(token, None)

    def __len__(self) -> int:
        return len(self._sessions)


def new_csrf() -> str:
    return secrets.token_urlsafe(32)


def csrf_matches(expected: str, supplied: str | None) -> bool:
    return bool(supplied) and hmac.compare_digest(expected, supplied)
