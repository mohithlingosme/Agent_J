"""Password hashing, TOTP, lockout and server-side sessions."""

from __future__ import annotations

import base64
import json
import re
import time
from datetime import datetime, timezone

import pytest

from lexbrief.admin import auth
from lexbrief.config import Settings


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    return Settings.from_env()


def test_password_hash_round_trip_and_minimum_length(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    encoded = auth.hash_password("correct horse battery")
    assert encoded.startswith("pbkdf2_sha256$600000$")
    assert auth.verify_password("correct horse battery", encoded)
    assert not auth.verify_password("wrong horse battery", encoded)
    assert not auth.verify_password("anything", "garbage")
    with pytest.raises(auth.AuthError):
        auth.hash_password("short")

    payload = auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    assert payload["admin_id"] == "editor"
    assert auth.authenticate(settings, "editor", "correct horse battery") == "editor"
    assert auth.credentials_path(settings).is_file()


def test_wrong_id_and_password_share_one_message(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    with pytest.raises(auth.AuthError) as wrong_password:
        auth.authenticate(settings, "editor", "nope nope nope")
    with pytest.raises(auth.AuthError) as wrong_id:
        auth.authenticate(settings, "intruder", "correct horse battery")
    assert str(wrong_password.value) == str(wrong_id.value) == "invalid credentials"


def test_five_failures_lock_the_account_and_success_clears(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    for _ in range(auth.MAX_FAILURES - 1):
        with pytest.raises(auth.AuthError) as failure:
            auth.authenticate(settings, "editor", "wrong password")
        assert not isinstance(failure.value, auth.LockedOut)
    with pytest.raises(auth.LockedOut):
        auth.authenticate(settings, "editor", "wrong password")
    assert auth.lock_remaining(settings) > 0
    assert auth.lock_remaining(settings) <= auth.LOCK_SECONDS
    with pytest.raises(auth.LockedOut):
        auth.authenticate(settings, "editor", "correct horse battery")

    auth.clear_failures(settings)
    assert auth.authenticate(settings, "editor", "correct horse battery") == "editor"


def _write_state(settings, payload: str) -> None:
    path = settings.admin_root / "login_state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")


def test_a_real_lock_is_honoured_and_capped(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    _write_state(
        settings,
        json.dumps({"failures": 0, "locked_until": time.time() + auth.LOCK_SECONDS}),
    )
    assert auth.lock_status(settings) == {
        "remaining": pytest.approx(auth.LOCK_SECONDS, abs=2),
        "discarded": 0,
    }
    with pytest.raises(auth.LockedOut) as locked:
        auth.authenticate(settings, "editor", "correct horse battery")
    assert locked.value.seconds <= auth.LOCK_SECONDS
    # A wait longer than the lock itself but inside the ceiling is still a lock,
    # and it is reported capped at the lock rather than as its true remainder.
    _write_state(
        settings,
        json.dumps({"failures": 0, "locked_until": time.time() + auth.LOCK_CEILING_SECONDS}),
    )
    assert auth.lock_status(settings)["discarded"] == 0
    assert auth.lock_remaining(settings) == auth.LOCK_SECONDS


def test_a_clock_jump_cannot_lock_the_panel_for_days(monkeypatch, tmp_path):
    """The host's clock has been corrected after drifting by weeks.

    A ``locked_until`` written before that correction reads as a lockout of
    ~43200 minutes, which made the panel unreachable for a mistake in the
    machine's clock rather than a mistake in someone's password.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    three_days = auth.LOCK_SECONDS + 3 * 24 * 3600
    _write_state(
        settings,
        json.dumps({"failures": 0, "locked_until": time.time() + three_days}),
    )
    status = auth.lock_status(settings)
    assert status["remaining"] == 0
    assert status["discarded"] == pytest.approx(three_days, abs=2)
    # Reading the state does not rewrite it: the login page can keep naming the
    # moved clock every refresh until a failure or a reset replaces the record.
    assert auth.lock_status(settings) == status
    assert json.loads(
        (settings.admin_root / "login_state.json").read_text(encoding="utf-8")
    )["locked_until"] > time.time() + auth.LOCK_CEILING_SECONDS
    # And the panel is signable again.
    assert auth.authenticate(settings, "editor", "correct horse battery") == "editor"


def test_an_impossible_lock_does_not_swallow_a_new_failure(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    _write_state(
        settings,
        json.dumps({"failures": 0, "locked_until": time.time() + 30 * 24 * 3600}),
    )
    for _ in range(auth.MAX_FAILURES - 1):
        with pytest.raises(auth.AuthError) as failure:
            auth.authenticate(settings, "editor", "wrong password")
        assert not isinstance(failure.value, auth.LockedOut)
    with pytest.raises(auth.LockedOut) as locked:
        auth.authenticate(settings, "editor", "wrong password")
    assert locked.value.seconds <= auth.LOCK_SECONDS
    assert auth.lock_status(settings)["discarded"] == 0


def test_an_unreadable_state_file_never_blocks_the_login_page(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    for payload in [
        "",
        "not json at all",
        "[1, 2, 3]",
        '{"failures": "many", "locked_until": "soon"}',
        '{"failures": null, "locked_until": null}',
        '{"failures": -4, "locked_until": "NaN"}',
    ]:
        _write_state(settings, payload)
        assert auth.lock_status(settings) == {"remaining": 0, "discarded": 0}
        assert auth.authenticate(settings, "editor", "correct horse battery") == "editor"


def test_machine_clock_is_named_in_utc():
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", auth.machine_clock())
    assert auth.machine_clock()[:4] == str(datetime.now(timezone.utc).year)


def test_register_failure_reports_the_whole_lock(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    for _ in range(auth.MAX_FAILURES - 1):
        assert auth.register_failure(settings) == 0
    assert auth.register_failure(settings) == auth.LOCK_SECONDS
    assert auth.lock_remaining(settings) > 0


def test_totp_matches_rfc_6238_vectors():
    secret = base64.b32encode(b"12345678901234567890").decode("ascii")
    assert auth.totp_code(secret, at=59) == "287082"
    assert auth.totp_code(secret, at=1111111109) == "081804"
    assert auth.verify_totp(secret, "287082", at=59)
    assert auth.verify_totp(secret, "287082", at=89)  # one step either side
    assert not auth.verify_totp(secret, "287082", at=200)
    assert not auth.verify_totp(secret, "abcdef")
    assert "otpauth://totp/" in auth.provisioning_uri(secret, "editor")


def test_totp_is_required_when_configured(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    secret = auth.new_totp_secret()
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret=secret)
    assert auth.totp_enabled(settings)
    with pytest.raises(auth.AuthError):
        auth.authenticate(settings, "editor", "correct horse battery", "")
    with pytest.raises(auth.AuthError):
        auth.authenticate(settings, "editor", "correct horse battery", "000000")
    auth.clear_failures(settings)
    code = auth.totp_code(secret)
    assert auth.authenticate(settings, "editor", "correct horse battery", code) == "editor"


def test_totp_step_names_the_counter_a_code_answers_to():
    secret = base64.b32encode(b"12345678901234567890").decode("ascii")
    assert auth.totp_step(secret, "287082", at=59) == 1
    assert auth.totp_step(secret, "287082", at=89) == 1, "matched one step back, and says so"
    assert auth.totp_step(secret, "287082", at=200) is None
    assert auth.totp_step(secret, "abcdef") is None
    assert auth.totp_step("not base32 at all", "123456") is None


def test_an_authenticator_code_is_accepted_once_per_step(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    secret = auth.new_totp_secret()
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret=secret)
    base = 1_700_000_000
    monkeypatch.setattr(auth.time, "time", lambda: float(base))
    code = auth.totp_code(secret)
    assert auth.authenticate(settings, "editor", "correct horse battery", code) == "editor"
    assert auth.last_totp_step(settings) == base // auth.TOTP_STEP
    with pytest.raises(auth.ReplayedCode):
        auth.authenticate(settings, "editor", "correct horse battery", code)


def test_a_replay_is_not_tallied_as_a_wrong_password(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    secret = auth.new_totp_secret()
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret=secret)
    base = 1_700_000_000
    monkeypatch.setattr(auth.time, "time", lambda: float(base))
    code = auth.totp_code(secret)
    auth.authenticate(settings, "editor", "correct horse battery", code)
    with pytest.raises(auth.ReplayedCode):
        auth.authenticate(settings, "editor", "correct horse battery", code)
    # The password was right. Counting the replay against it would let a double submit
    # from the owner's own browser walk them into a fifteen minute lockout.
    assert auth._load_state(settings)["failures"] == 0
    assert auth.lock_remaining(settings) == 0


def test_the_next_step_of_the_same_secret_opens_the_door_again(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    secret = auth.new_totp_secret()
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret=secret)
    clock = [1_700_000_000]
    monkeypatch.setattr(auth.time, "time", lambda: float(clock[0]))
    auth.authenticate(settings, "editor", "correct horse battery", auth.totp_code(secret))
    clock[0] += auth.TOTP_STEP * 2
    assert auth.authenticate(settings, "editor", "correct horse battery", auth.totp_code(secret))


def test_a_damaged_replay_record_is_no_record(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    secret = auth.new_totp_secret()
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret=secret)
    path = auth._totp_path(settings)
    base = 1_700_000_000
    monkeypatch.setattr(auth.time, "time", lambda: float(base))
    code = auth.totp_code(secret)
    for body in ["{not json", "[]", '{"step": "many"}', '{"step": null}', "3"]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        assert auth.last_totp_step(settings) is None, body
        assert auth.authenticate(settings, "editor", "correct horse battery", code) == "editor"


def test_sessions_expire_and_are_bound_to_the_client():
    store = auth.SessionStore()
    session = store.create("editor", "127.0.0.1")
    assert store.get(session.token, "127.0.0.1") is session
    assert store.get(session.token, "10.0.0.5") is None
    assert store.get("unknown", "127.0.0.1") is None

    session = store.create("editor", "127.0.0.1")
    session.last_seen = time.time() - auth.SESSION_IDLE_SECONDS - 1
    assert store.get(session.token, "127.0.0.1") is None

    session = store.create("editor", "127.0.0.1")
    session.created = time.time() - auth.SESSION_MAX_SECONDS - 1
    assert store.get(session.token, "127.0.0.1") is None

    session = store.create("editor", "127.0.0.1")
    store.destroy(session.token)
    assert store.get(session.token, "127.0.0.1") is None
    assert auth.csrf_matches(session.csrf, session.csrf)
    assert not auth.csrf_matches(session.csrf, "wrong")


def test_a_usable_or_absent_credential_file_reports_no_problem(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    assert auth.credential_problem(settings) == ""
    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="")
    assert auth.credential_problem(settings) == ""


def test_a_damaged_credential_file_says_so_instead_of_claiming_there_is_none(monkeypatch, tmp_path):
    """`load_credentials` is silent about *why*, and the wrong why is destructive.

    An owner told "no admin is configured" runs setup, which writes a new admin id
    and a new TOTP secret -- and that secret is printed once, ever.
    """
    settings = _settings(monkeypatch, tmp_path)
    path = auth.credentials_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    for body, needle in [
        ("", "not valid JSON"),
        ('{"admin_id": "editor", "pass', "not valid JSON"),
        ('[{"admin_id": "editor"}]', "not an object"),
        ('{"admin_id": "  ", "password_hash": "pbkdf2_sha256$1$a$b"}', "names no admin id"),
        ('{"admin_id": "editor", "password_hash": "bcrypt$xyz"}', "PBKDF2-SHA256"),
        ('{"admin_id": "editor"}', "PBKDF2-SHA256"),
    ]:
        path.write_text(body, encoding="utf-8")
        assert auth.load_credentials(settings) is None
        problem = auth.credential_problem(settings)
        assert needle in problem, (body, problem)
        # A diagnosis must not echo the file: it reaches the terminal and the
        # action log, neither of which should carry a password hash.
        assert "pbkdf2_sha256$1$a$b" not in problem
        assert "bcrypt" not in problem


def test_an_unreadable_credential_file_is_reported_not_mimicked(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.credentials_path(settings).mkdir(parents=True)
    assert auth.load_credentials(settings) is None
    assert "cannot be read" in auth.credential_problem(settings)


def test_a_damaged_file_is_never_called_a_missing_admin(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    path = auth.credentials_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    broken = '{"admin_id": "editor", "password_hash": "sha256$old"}'
    path.write_text(broken, encoding="utf-8")

    with pytest.raises(auth.AuthError) as login:
        auth.authenticate(settings, "editor", "correct horse battery")
    assert "credential file exists" in str(login.value)
    assert "do not run setup" in str(login.value)
    with pytest.raises(auth.AuthError) as reset:
        auth.set_password(settings, "a new correct horse")
    assert "not a password reset" in str(reset.value)

    # Neither refusal touched anything: no rewrite, and no failed-login counted.
    assert path.read_text(encoding="utf-8") == broken
    assert auth.lock_remaining(settings) == 0

