"""Owner-only storage, and the ordering that keeps it from becoming an outage.

``os.chmod(path, 0o600)`` does not restrict access on Windows: the mode bits map onto the
read-only attribute there, and the security descriptor a file actually carries is the one it
inherited from its directory. Three writers used to treat that call as the protection, so
``data\\admin\\admin.json`` -- the only copy of the authenticator secret on this machine --
was readable by every principal the parent allows. :mod:`lexbrief.privatefile` applies the
NTFS entry instead, and these tests hold the two properties that make that safe:

* the grant is applied **before** inherited entries are dropped, so no order of failure can
  leave the owner unable to read their own credential;
* a step that cannot be verified puts the old ACL back and says so, because a defensive
  feature that makes the panel unreachable is the defect task #48 was about.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from lexbrief import privatefile


def _done(stdout: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr="")


class FakeRun:
    """Records every helper call; answers ``whoami`` and takes ``icacls`` from a hook."""

    def __init__(self, *, identity: bool = True, icacls=None):
        self.calls: list[list[str]] = []
        self.identity = identity
        self.icacls = icacls

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        if args[0] == "whoami":
            if len(args) == 1:
                return _done("LATITUDE\\mohit\n")
            if not self.identity:
                return _done("", 1)
            return _done('"LATITUDE\\mohit","S-1-5-21-1-2-3-1001"\n')
        if self.icacls is not None:
            return self.icacls(args)
        return _done("")

    @property
    def flags(self) -> list[str]:
        """The switch each icacls *write* was made with, in order.

        Plain read-backs are left out: they change nothing, and a test about ordering wants the
        sequence of steps, not the sequence of calls.
        """
        return [
            switch
            for call in self.calls
            if call[0] == "icacls"
            for switch in [next((item for item in call if item.startswith("/")), "")]
            if switch
        ]


@pytest.fixture(autouse=True)
def _fresh_identity(monkeypatch):
    monkeypatch.setattr(privatefile, "_identity", None)
    yield


class FakeIcacls:
    """A small model of what ``icacls`` does to an access list, not of what it prints.

    These tests are about the state a file ends in, and the state this module exists to avoid
    -- an access list with *nothing* in it, which shuts the owner out as completely as it shuts
    out a thief -- is one a scripted reply per call would have to remember by hand. So the
    model keeps the list and applies the switches to it, including the two shapes a real file
    arrives with: entries marked ``(I)``, which ``/inheritance:r`` can drop, and explicit
    entries, which only ``/remove:g`` can.

    Lists are keyed by the path in the call, because one ``write_private`` walks three of them
    -- the directory it had to create, the ``.part`` it wrote, the file it replaced -- and a model
    that answered for all three out of one list would let the code be tested against a picture no
    real file ever showed.
    """

    def __init__(self, path, *, entries, inheritable=(), refuse=(), other=None):
        self.default = list(entries)
        self.inheritable = list(inheritable)
        self.refuse = list(refuse)
        self.lists: dict[str, list[str]] = {str(path): list(entries)}
        for name, rows in (other or {}).items():
            self.lists[str(name)] = list(rows)
        self.calls: list[list[str]] = []
        self.target = str(path)
        self.entries = self.lists[self.target]

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        self.target = str(args[1])
        self.entries = self.lists.setdefault(self.target, list(self.default))
        switch = next((item for item in args if item.startswith("/")), "")
        if switch in self.refuse:
            return _done("Access is denied.", 1)
        if switch == "/grant:r":
            given = args[args.index("/grant:r") + 1]
            who = given.split(":")[0].lstrip("*").lower()
            #: ``icacls`` was told to grant ``F`` for a file or ``(OI)(CI)F`` for a directory,
            #: and prints either back with the rights in their own parentheses.
            flags = given.split(":", 1)[1][:-1] if given.endswith("F") else ""
            self.entries = [row for row in self.entries if not self._is(row, who)]
            self.entries.append(f"LATITUDE\\mohit:{flags}(F)")
        elif switch == "/grant":
            self.entries.append("LATITUDE\\mohit:(F)")
        elif switch == "/inheritance:r":
            self.entries = [row for row in self.entries if "(I)" not in row]
        elif switch in ("/inheritance:e", "/reset"):
            kept = [row for row in self.entries if "(I)" not in row]
            self.entries = kept + [self._inherit(row) for row in self.inheritable]
        elif switch == "/remove:g":
            gone = {item.lstrip("*").lower() for item in args[args.index("/remove:g") + 1:]}
            gone.discard("/q")
            self.entries = [row for row in self.entries if not self._is(row, gone)]
        self.lists[self.target] = self.entries
        first, rest = (self.entries[:1] or [""]), self.entries[1:]
        body = f"{self.target} {first[0]}\n" + "".join(f"{' ' * 20}{row}\n" for row in rest)
        return _done(body + "\nSuccessfully processed 1 files; Failed processing 0 files\n")

    @staticmethod
    def _inherit(row: str) -> str:
        """The same entry as a child sees it: ``icacls`` marks the copy, not the source."""
        name, _, rights = row.partition(":")
        return row if "(I)" in row else f"{name}:(I){rights}"

    @staticmethod
    def _is(row: str, principals) -> bool:
        name = row.split(":(")[0].strip().lower()
        sid = "s-1-5-21-1-2-3-1001"
        if isinstance(principals, str):
            principals = {principals}
        return name in principals or (name == "latitude\\mohit" and sid in principals)


def _windows(monkeypatch, path, **model) -> tuple[FakeRun, FakeIcacls]:
    """Put ``privatefile`` on Windows with a file whose access list is ``model``."""
    icacls = FakeIcacls(path, **model)
    run = FakeRun(icacls=icacls)
    monkeypatch.setattr(privatefile, "_WINDOWS", True)
    monkeypatch.setattr(privatefile, "_run", run)
    return run, icacls


def _as_windows(monkeypatch, run: FakeRun | None = None) -> FakeRun:
    run = run or FakeRun()
    monkeypatch.setattr(privatefile, "_WINDOWS", True)
    monkeypatch.setattr(privatefile, "_run", run)
    return run


# -- who the owner is -------------------------------------------------------


def test_the_grant_is_made_to_the_sid_and_the_check_accepts_the_name(monkeypatch):
    run = _as_windows(monkeypatch)
    who = privatefile._identity_for()
    assert who["grant"] == "*s-1-5-21-1-2-3-1001", "icacls takes a SID with no shell quoting"
    assert "latitude\\mohit" in who["names"], "icacls prints the resolved name, not the SID"
    assert [call[0] for call in run.calls] == ["whoami", "whoami"], "resolved once per process"


def test_no_identity_means_no_change_to_the_acl(monkeypatch, tmp_path):
    run = _as_windows(monkeypatch, FakeRun(identity=False))
    assert privatefile.protect(tmp_path / "admin.json") == (
        "inherited (no account identifier available)"
    )
    assert [call[0] for call in run.calls] == ["whoami"], "it does not even try icacls"


# -- the ordering and the recovery -----------------------------------------


def test_the_grant_precedes_the_inheritance_strip(monkeypatch, tmp_path):
    path = tmp_path / "admin.json"
    path.write_text('{"a": 1}', encoding="utf-8")
    run, icacls = _windows(
        monkeypatch,
        path,
        entries=["LATITUDE\\mohit:(I)(F)", "BUILTIN\\Administrators:(I)(F)"],
    )
    assert privatefile.protect(path) == "owner-only"
    assert run.flags[:2] == ["/grant:r", "/inheritance:r"], (
        "dropping inherited entries first is how a file loses every reader"
    )
    assert icacls.entries == ["LATITUDE\\mohit:(F)"]


def test_explicit_entries_are_removed_by_name_rather_than_reset_away(monkeypatch, tmp_path):
    """The shape that made ``write_private`` lock itself out, seen on a real NTFS tree.

    Inside a directory whose own inheritance has already been stripped, a new file gets
    *explicit* copies of the owner, Administrators and SYSTEM -- so ``/inheritance:r`` finds
    nothing to drop and the file still has two other principals in it. Resetting there does not
    narrow the list, it empties it, because the parent has nothing inheritable left to give back.
    """
    path = tmp_path / "admin.json"
    path.write_text('{"a": 1}', encoding="utf-8")
    run, icacls = _windows(
        monkeypatch,
        path,
        entries=[
            "LATITUDE\\mohit:(F)",
            "BUILTIN\\Administrators:(F)",
            "NT AUTHORITY\\SYSTEM:(F)",
        ],
    )
    assert privatefile.protect(path) == "owner-only"
    assert run.flags == ["/grant:r", "/inheritance:r", "/remove:g"]
    assert icacls.entries == ["LATITUDE\\mohit:(F)"]
    assert "/reset" not in run.flags, "the recovery is not a step on the success path"


def test_a_directory_gets_the_inheritable_form_of_the_grant(monkeypatch, tmp_path):
    """``:F`` on a directory protects the directory alone; ``(OI)(CI)F`` protects what lands in it.

    The files are what hold the secrets, but a grant that stops at the door is how a fresh
    install ends up with an owner-only ``admin.json`` sitting in a ``data\\admin`` that
    ``BUILTIN\\Users`` may still write to -- and deleting the file is its own outage.
    """
    root = tmp_path / "admin"
    root.mkdir()
    run, icacls = _windows(monkeypatch, root, entries=["LATITUDE\\mohit:(I)(OI)(CI)(F)"])
    assert privatefile.protect_directory(root) == "owner-only"
    assert icacls.entries == ["LATITUDE\\mohit:(OI)(CI)(F)"], icacls.entries
    assert run.calls[-3] == [
        "icacls", str(root), "/grant:r", "*s-1-5-21-1-2-3-1001:(OI)(CI)F", "/q"
    ], run.calls

    secret = tmp_path / "admin.json"
    secret.write_text('{"a": 1}', encoding="utf-8")
    file_run, file_icacls = _windows(monkeypatch, secret, entries=["LATITUDE\\mohit:(I)(F)"])
    assert privatefile.protect(secret) == "owner-only"
    assert file_icacls.entries == ["LATITUDE\\mohit:(F)"], "a file takes no inheritable flags"
    assert file_run.flags == ["/grant:r", "/inheritance:r"]


def test_write_private_narrows_a_directory_it_has_to_create(monkeypatch, tmp_path):
    """The first secret written to a fresh admin root should not inherit the world's access.

    Only a directory this call created is touched: changing the access on a path that was
    already there is ``admin protect``'s deliberate act, not a side effect of a write.
    """
    root = tmp_path / "admin"
    path = root / "admin.json"
    run, icacls = _windows(
        monkeypatch,
        path,
        entries=["LATITUDE\\mohit:(F)", "BUILTIN\\Administrators:(F)"],
        inheritable=["LATITUDE\\mohit:(OI)(CI)(F)"],
        other={
            root: [
                "LATITUDE\\mohit:(I)(OI)(CI)(F)",
                "BUILTIN\\Users:(I)(OI)(CI)(RX)",
            ]
        },
    )
    assert privatefile.write_private(path, '{"a": 1}') == "owner-only"
    assert icacls.lists[str(root)] == ["LATITUDE\\mohit:(OI)(CI)(F)"], (
        "the group's inheritable entry is gone; the owner's is handed down"
    )
    assert run.calls[2] == [
        "icacls", str(root), "/grant:r", "*s-1-5-21-1-2-3-1001:(OI)(CI)F", "/q"
    ], (
        "the directory is tightened before anything is written into it"
    )
    narrowed = [call for call in run.calls if "/grant:r" in call and call[1] == str(root)]
    assert len(narrowed) == 1, "the directory is narrowed once, not on every write"
    assert not any("/reset" in call for call in run.calls), "nothing here needed the recovery"


def test_an_emptied_access_list_is_handed_back_rather_than_reported_as_owner_only(
    monkeypatch, tmp_path
):
    """``icacls`` printing the path with no entries under it means nobody can open the file.

    Read as "nothing to interpret" it reads as a success -- which is how a defensive feature
    becomes the outage task #48 was about. Here the list is treated as hostile, restored, and
    reported as not protected.
    """
    path = tmp_path / "admin.json"
    path.write_text('{"a": 1}', encoding="utf-8")
    run, icacls = _windows(
        monkeypatch,
        path,
        entries=["LATITUDE\\mohit:(F)", "BUILTIN\\Administrators:(F)"],
        refuse=["/remove:g"],
    )
    report = privatefile.protect(path)
    assert report.startswith("inherited (icacls refused to remove"), report
    assert not privatefile.is_protected(report)
    assert icacls.entries, "the recovery leaves at least the owner in the list"
    assert run.flags[-3:] == ["/reset", "/grant:r", "/inheritance:e"]


def test_an_empty_dacl_is_reported_as_unreachable_not_as_protection(monkeypatch, tmp_path):
    path = tmp_path / "admin.json"
    path.write_text("{}", encoding="utf-8")
    _windows(monkeypatch, path, entries=[], inheritable=[])
    state = privatefile.acl_state(path)
    assert state == "unreachable (its access list holds no entry at all)"
    assert not privatefile.is_protected(state)


def test_a_tightened_file_that_cannot_be_read_is_handed_back(monkeypatch, tmp_path):
    path = tmp_path / "admin.json"
    path.write_text('{"a": 1}', encoding="utf-8")
    run, icacls = _windows(monkeypatch, path, entries=["LATITUDE\\mohit:(I)(F)"])
    monkeypatch.setattr(
        privatefile,
        "_still_usable",
        lambda _path: any("/reset" in call for call in run.calls),
    )
    report = privatefile.protect(path)
    assert report == "inherited (the tightened path could not be read back)", report
    assert not privatefile.is_protected(report)
    assert run.flags[-3:] == ["/reset", "/grant:r", "/inheritance:e"]
    assert icacls.entries, "the recovery did not leave the file with nobody in it"
    assert path.read_text(encoding="utf-8") == '{"a": 1}', "the credential is still there"


def test_a_recovery_that_also_fails_says_so_loudly(monkeypatch, tmp_path):
    """The one report that must not read as "still inherited".

    ``_still_usable`` being False *after* the recovery means the panel is already unreachable,
    which is a different kind of bad news than a file that simply stayed open to the group.
    """
    path = tmp_path / "admin.json"
    path.write_text('{"a": 1}', encoding="utf-8")
    run, icacls = _windows(monkeypatch, path, entries=["LATITUDE\\mohit:(I)(F)"])
    monkeypatch.setattr(privatefile, "_still_usable", lambda _path: False)
    report = privatefile.protect(path)
    assert report.startswith("unusable ("), report
    assert not privatefile.is_protected(report)
    assert "/reset" in run.flags, "it tried the recovery before giving up on it"
    assert path.read_text(encoding="utf-8") == '{"a": 1}', "the bytes were never at risk"


def test_a_second_principal_is_removed_before_the_attempt_is_given_up(monkeypatch, tmp_path):
    path = tmp_path / "admin.json"
    path.write_text("{}", encoding="utf-8")
    run, icacls = _windows(
        monkeypatch,
        path,
        entries=["LATITUDE\\mohit:(I)(F)", "BUILTIN\\Users:(I)(RX)"],
    )
    assert privatefile.protect(path) == "owner-only"
    assert icacls.entries == ["LATITUDE\\mohit:(F)"]
    assert "/reset" not in run.flags

    # And when even the removal leaves someone else in the list, the file goes back as it was.
    path2 = tmp_path / "second.json"
    path2.write_text("{}", encoding="utf-8")
    run2, icacls2 = _windows(
        monkeypatch,
        path2,
        entries=["LATITUDE\\mohit:(F)", "S-1-5-21-9-9-9-9:(F)"],
        refuse=["/remove:g"],
    )
    assert privatefile.protect(path2).startswith("inherited (")
    assert not privatefile.is_protected(privatefile.acl_state(path2)) or icacls2.entries
    assert "/reset" in run2.flags
    assert path2.read_text(encoding="utf-8") == "{}"


def test_a_refused_grant_leaves_the_file_exactly_as_it_was(monkeypatch, tmp_path):
    path = tmp_path / "admin.json"
    path.write_text("{}", encoding="utf-8")

    def icacls(args: list[str]) -> subprocess.CompletedProcess[str]:
        if "/grant:r" in args:
            return _done("Access is denied.", 1)
        raise AssertionError("nothing after a refused grant should run")

    run = _as_windows(monkeypatch, FakeRun(icacls=icacls))
    assert privatefile.protect(path) == "inherited (icacls refused the grant)"
    assert run.flags == ["/grant:r"]


# -- reading icacls back ----------------------------------------------------


def test_icacls_prints_the_path_once_and_indents_the_rest(tmp_path):
    path = tmp_path / "admin.json"
    assert privatefile._principal(path, f"{path} NT AUTHORITY\\SYSTEM:(I)(F)") == (
        "nt authority\\system"
    )
    assert privatefile._principal(path, "              LATITUDE\\mohit:(I)(F)") == "latitude\\mohit"


def test_output_this_code_cannot_read_is_none_rather_than_a_verdict(monkeypatch, tmp_path):
    _as_windows(monkeypatch)
    monkeypatch.setattr(privatefile, "_run", lambda args: _done("Access is denied.", 1))
    assert privatefile._owner_only(tmp_path / "admin.json") is None


def test_the_report_recognises_both_platforms():
    assert privatefile.is_protected("owner-only")
    assert privatefile.is_protected("owner-only (granted; the entry list could not be read back)")
    assert privatefile.is_protected("mode 0600")
    assert privatefile.is_protected("mode 0700")
    assert not privatefile.is_protected("mode 0755")
    assert not privatefile.is_protected("inherited (no account identifier available)")
    assert not privatefile.is_protected("unusable (the recovery did not restore access either)")
    assert not privatefile.is_protected(
        "unreachable (its access list holds no entry at all)"
    )
    assert not privatefile.is_protected("mode 0644")
    assert not privatefile.is_protected("")


# -- the POSIX branch -------------------------------------------------------


def test_on_posix_a_new_directory_gets_the_traverse_bit(monkeypatch, tmp_path):
    """``0600`` protects a file and ruins a directory: without ``x`` nothing can enter it.

    Reaching for the file mode here would produce a credential directory its own owner cannot
    write into -- the same outage as an empty DACL, with a friendlier error message.
    """
    monkeypatch.setattr(privatefile, "_WINDOWS", False)
    seen: list[tuple[str, int]] = []
    monkeypatch.setattr(
        privatefile.os, "chmod", lambda target, mode: seen.append((Path(target).name, mode))
    )
    path = tmp_path / "admin" / "admin.json"
    assert privatefile.write_private(path, "{}") == "mode 0600"
    assert seen == [("admin", 0o700), ("admin.json", 0o600)], (
        "the directory is narrowed once, and the file keeps the file mode"
    )


def test_on_posix_the_mode_is_set_before_the_replace_and_failures_are_reported(monkeypatch, tmp_path):
    path = tmp_path / "admin.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(privatefile, "_WINDOWS", False)
    seen: list[int] = []
    monkeypatch.setattr(privatefile.os, "chmod", lambda target, mode: seen.append(mode))
    assert privatefile.protect(path) == "mode 0600"
    assert seen == [0o600]

    def refuse(target, mode):
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(privatefile.os, "chmod", refuse)
    assert privatefile.protect(path) == "mode unchanged (chmod failed: Operation not permitted)"
    assert path.exists(), "a failed protection never eats the file"


def test_acl_state_names_an_absent_file_without_running_anything(monkeypatch, tmp_path):
    def no_calls(args):  # pragma: no cover - reaching this is the failure
        raise AssertionError(f"no helper call for a missing file, got {args}")

    monkeypatch.setattr(privatefile, "_run", no_calls)
    assert privatefile.acl_state(tmp_path / "nothing.json") == "absent"


# -- the writer -------------------------------------------------------------


def test_write_private_leaves_no_temporary_and_keeps_the_bytes(monkeypatch, tmp_path):
    path = tmp_path / "youtube_oauth.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    _windows(monkeypatch, path, entries=["LATITUDE\\mohit:(I)(F)"], inheritable=["LATITUDE\\mohit:(F)"])
    assert privatefile.write_private(path, '{"token": "x"}\n') == "owner-only"
    assert path.read_text(encoding="utf-8") == '{"token": "x"}\n'
    assert not path.with_name(path.name + ".part").exists(), "an interrupted write would look valid"


def test_a_write_the_protection_breaks_leaves_no_half_written_credential(monkeypatch, tmp_path):
    """The second write can fail for access reasons the first one did not.

    That is exactly what happened on a real tree once the containing directory had been
    tightened: the temporary came back with an empty access list, the write raised, and the
    unreadable ``.part`` stayed in the credential directory. Whatever the cause, the promise is
    that the caller's file is untouched and no orphan is left behind.
    """
    path = tmp_path / "admin.json"
    path.write_text('{"old": true}', encoding="utf-8")
    _windows(monkeypatch, path, entries=["LATITUDE\\mohit:(I)(F)"], inheritable=["LATITUDE\\mohit:(F)"])
    real_write_text = Path.write_text

    def refuse(self, data, *args, **kwargs):
        if str(data) and len(str(data)) > 12:
            raise OSError(13, "Permission denied")
        return real_write_text(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", refuse)
    with pytest.raises(OSError):
        privatefile.write_private(path, '{"token": "a fresh secret"}')
    assert path.read_text(encoding="utf-8") == '{"old": true}'
    assert not list(tmp_path.glob("*.part")), "an unreadable orphan is worse than an error"


def test_write_private_protects_the_file_before_the_secret_is_written(monkeypatch, tmp_path):
    order: list[str] = []
    monkeypatch.setattr(privatefile, "_WINDOWS", True)
    monkeypatch.setattr(privatefile, "_identity_for", lambda: {"grant": "*s-1", "names": {"a"}})
    monkeypatch.setattr(privatefile, "_owner_only", lambda _path: True)

    def spy_run(args):
        switch = next((item for item in args if item.startswith("/")), "")
        if switch:  # a plain read-back of the entry list is not a step being promised
            order.append(switch)
        return _done("")

    real_write_text = Path.write_text

    def spy_write_text(self, data, *args, **kwargs):
        if str(data):  # the empty first write only exists to make a file to protect
            order.append(f"content:{len(str(data))}")
        return real_write_text(self, data, *args, **kwargs)

    monkeypatch.setattr(privatefile, "_run", spy_run)
    monkeypatch.setattr(Path, "write_text", spy_write_text)
    path = tmp_path / "admin.json"
    privatefile.write_private(path, "secret")
    assert order == [
        "/grant:r",
        "/inheritance:r",
        "content:6",
        "/grant:r",
        "/inheritance:r",
    ], order


def test_write_private_creates_the_directory_it_needs(monkeypatch, tmp_path):
    monkeypatch.setattr(privatefile, "_WINDOWS", False)
    monkeypatch.setattr(privatefile.os, "chmod", lambda *args, **kwargs: None)
    path = tmp_path / "deep" / "nested" / "admin.json"
    privatefile.write_private_json(path, {"admin_id": "editor"})
    assert '"admin_id": "editor"' in path.read_text(encoding="utf-8")


# -- the real thing ---------------------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="NTFS access control lists only exist on Windows")
def test_a_real_file_on_this_machine_ends_up_owner_only(tmp_path):
    path = tmp_path / "admin.json"
    report = privatefile.write_private(path, '{"probe": true}')
    assert privatefile.is_protected(report), report
    listed = subprocess.run(
        ["icacls", str(path)], capture_output=True, text=True, check=False
    ).stdout
    entries = [line for line in listed.splitlines() if ":(" in line]
    assert len(entries) == 1, f"expected one access entry, got:\n{listed}"
    assert "(I)" not in entries[0], "an inherited entry survived the tightening"
    assert path.read_text(encoding="utf-8") == '{"probe": true}'


@pytest.mark.skipif(os.name != "nt", reason="NTFS access control lists only exist on Windows")
def test_a_fresh_credential_directory_hands_its_grant_down(tmp_path):
    """A first write to a new admin root leaves no group-reachable directory behind.

    ``admin.json`` on its own is only half the story: a directory another local account may
    write into is a directory it may empty, and deleting the credential is as effective as
    reading it. The grant therefore carries ``(OI)(CI)``, which is also what a later file in
    that directory inherits.
    """
    root = tmp_path / "admin"
    assert privatefile.is_protected(privatefile.write_private(root / "admin.json", '{"a": 1}'))
    assert privatefile.acl_state(root) == "owner-only"
    listed = subprocess.run(
        ["icacls", str(root)], capture_output=True, text=True, check=False
    ).stdout
    rows = [line for line in listed.splitlines() if ":(" in line]
    assert len(rows) == 1, f"expected one entry on the credential directory:\n{listed}"
    assert "(OI)(CI)" in rows[0], f"the grant does not reach new children:\n{listed}"
    assert "(I)" not in rows[0].replace("(OI)", "").replace("(CI)", "")

    second = root / "youtube_oauth.json"
    assert privatefile.write_private(second, '{"b": 2}') == "owner-only"
    assert second.read_text(encoding="utf-8") == '{"b": 2}'
    assert privatefile.acl_state(root) == "owner-only"
    assert not list(root.glob("*.part"))


@pytest.mark.skipif(os.name != "nt", reason="NTFS access control lists only exist on Windows")
def test_writing_inside_an_already_tightened_directory_still_works(tmp_path):
    """The regression task #100 actually broke on, replayed against real NTFS.

    ``data\\admin`` has its own inheritance stripped, which is what ``admin protect`` does to
    it. That is the worst possible parent for a new file: with no inheritable entry left above
    it, Windows gives the file **explicit** copies of the owner, ``BUILTIN\\Administrators`` and
    ``NT AUTHORITY\\SYSTEM`` rather than inherited ones. So ``/inheritance:r`` finds nothing to
    drop, the old code concluded the tightening had failed, and ``/reset`` -- which now has no
    inheritable values to go back to -- emptied the access list. The next write raised
    ``PermissionError`` and left an unreadable ``admin.json.part`` in the credential directory.

    The assertions below are the two halves of that: the first proves the hostile precondition
    is real on this machine, the second proves the module walks out of it.
    """
    root = tmp_path / "admin"
    root.mkdir()
    who = privatefile._identity_for()
    assert who is not None, "this test is about the owner's own entry"
    # The parent exactly as the first version of this module left it, and as ``data\\admin``
    # really was when this broke: one explicit entry for the owner, carrying no inheritable
    # flags, with the directory's own inheritance stripped. ``protect`` builds that shape when
    # it grants a bare ``F``; the current code grants ``(OI)(CI)F`` and hands nothing hostile
    # down, so the precondition is made here rather than asked of the module.
    subprocess.run(
        ["icacls", str(root), "/grant:r", f"{who['grant']}:F", "/inheritance:r", "/q"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert privatefile.acl_state(root) == "owner-only"

    witness = root / "witness.json"
    witness.write_text("{}", encoding="utf-8")
    listed = subprocess.run(
        ["icacls", str(witness)], capture_output=True, text=True, check=False
    ).stdout
    entries = [line for line in listed.splitlines() if ":(" in line]
    assert len(entries) > 1, f"a new file should not arrive private already:\n{listed}"
    assert all("(I)" not in line for line in entries), (
        "these entries are explicit, so /inheritance:r cannot reach them:\n" + listed
    )

    path = root / "admin.json"
    report = privatefile.write_private(path, '{"probe": true}')
    assert privatefile.is_protected(report), report
    assert path.read_text(encoding="utf-8") == '{"probe": true}'
    assert not list(root.glob("*.part")), "the failed write used to leave one behind"
    assert privatefile.acl_state(path) == "owner-only"

    # And it is repeatable: a rotation writes over a file the previous run tightened.
    assert privatefile.is_protected(privatefile.write_private(path, '{"probe": 2}'))
    assert path.read_text(encoding="utf-8") == '{"probe": 2}'
    assert privatefile.acl_state(root) == "owner-only"


@pytest.mark.skipif(os.name != "nt", reason="NTFS access control lists only exist on Windows")
def test_the_production_secret_writers_all_land_owner_only(monkeypatch, tmp_path):
    """No caller has to remember to protect anything: the writers do it as they write.

    This is the promise the three old ``chmod`` calls only appeared to keep. Every file here
    also lands in the admin root as ``*.json``, which is exactly the set ``lexbrief-admin
    protect`` sweeps -- so a future secret written somewhere else, or with another suffix,
    fails this test rather than quietly staying world-readable.
    """
    from lexbrief.admin import auth
    from lexbrief.analytics import searchconsole
    from lexbrief.config import Settings
    from lexbrief.distribute import credentials

    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    settings = Settings.from_env()

    auth.create_admin(settings, "editor", "correct horse battery", totp_secret="SECRET3")
    auth.record_totp_step(settings, 1234)
    tokens = credentials.save_tokens(settings, "youtube", {"refresh_token": "rt"})
    authorisation = searchconsole.save_authorisation(settings, {"refresh_token": "rt"})
    written = [
        auth.credentials_path(settings),
        auth._totp_path(settings),
        Path(tokens),
        Path(authorisation),
    ]

    for path in written:
        assert path.is_file(), path
        state = privatefile.acl_state(path)
        assert privatefile.is_protected(state), (path, state)

    assert {item.name for item in Path(settings.admin_root).iterdir()} == {
        path.name for path in written
    }
    assert all(path.suffix == ".json" for path in written)
    assert all(path.parent == Path(settings.admin_root) for path in written)
    root_state = privatefile.acl_state(Path(settings.admin_root))
    assert privatefile.is_protected(root_state), (
        "the directory holds all four: " + root_state
    )
