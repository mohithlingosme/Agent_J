"""Owner-only storage for the files that hold a secret on this machine.

Four places write a credential-shaped file: the admin credential record, the login
lockout counter that sits beside it, the YouTube authorisation, and the Search Console
service account. Each of them used to call ``os.chmod(path, 0o600)`` and call the matter
settled, and on this machine that call settles nothing.

Windows has no owner/group/other mode bits. ``os.chmod`` there sets or clears the
read-only attribute and discards the rest, so a file written with a 0600 request keeps
whatever access control list its directory grants -- typically the interactive user,
``SYSTEM`` and the local Administrators group. The honest statement of the old behaviour
is in :mod:`lexbrief.distribute.credentials` itself: *"Windows ignores the mode bit; the
gitignored data directory is the real protection."* Ignoring a directory in version
control is not an access control; it is a publishing choice. On NTFS the access control
list is the mechanism that actually decides who can open ``admin.json``, so this module
applies it -- best effort, verified, and reversible.

POSIX is the opposite case: the mode there *is* real, but every writer set it after
putting the bytes on disk, which is the window the mode exists to close. So the order
here is create with 0600, then write, then publish with an atomic replace.

Two rules hold the whole module together, and both come from task #48, where a defensive
feature was the thing that made the panel unreachable:

* **Protecting a file never breaks the write.** Every external call is optional. If
  ``icacls`` is missing, blocked or confused, the file is still written and the reason is
  reported instead of raised.
* **Protecting a file never makes it unreadable to its owner.** The explicit grant is
  applied *before* inherited entries are removed, and the result is checked by reading
  the file back. A file that fails that check is reset to its inherited ACL -- a weaker
  permission than the one we wanted, and far better than a credential nobody can open,
  since nothing on this machine keeps a second copy of ``admin.json``.
"""

from __future__ import annotations

import csv
import io
import json
import os
import subprocess
from pathlib import Path
from typing import Any

__all__ = [
    "acl_state",
    "is_protected",
    "protect",
    "protect_directory",
    "write_private",
    "write_private_json",
]

#: Worst case is one subprocess per protection step, and only on Windows.
_TIMEOUT_SECONDS = 10.0

#: ``{grant, names}`` for the current account, resolved once per process.
_identity: dict[str, Any] | None = None

#: Read once, so a test can walk both branches on one machine.
_WINDOWS = os.name == "nt"


# -- the Windows side -------------------------------------------------------


def _run(args: list[str]) -> subprocess.CompletedProcess[str] | None:
    """Run a helper tool, or ``None`` for any reason at all. Never raises."""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": _TIMEOUT_SECONDS,
    }
    if _WINDOWS:
        # ``creationflags`` is refused on POSIX, so it is only ever passed where it means
        # something: it keeps a console window from flashing for every ACL check.
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(args, **kwargs)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _identity_for() -> dict[str, Any] | None:
    """Who has to be left with access, and the spellings ``icacls`` may use for them.

    The grant is made to the security identifier: it survives a display name with a space,
    a domain prefix and a rename, and ``icacls`` takes it in ``*S-1-…`` form with no shell
    quoting -- which matters, because none of this runs through a shell. The *check* has to
    accept the resolved account name as well, because that is what ``icacls`` prints for a
    SID it can map, and a checker that only recognised the SID would undo every grant.
    """
    global _identity
    if _identity is not None:
        return _identity
    names: set[str] = set()
    grant = ""
    done = _run(["whoami", "/user", "/fo", "csv", "/nh"])
    if done is not None and done.returncode == 0:
        for row in csv.reader(io.StringIO(done.stdout or "")):
            for field in row:
                text = field.strip()
                if text.startswith("S-") and len(text) > 10:
                    grant = f"*{text.lower()}"
                    names.update({grant, text.lower()})
    if not grant:
        return None
    named = _run(["whoami"])
    if named is not None and named.returncode == 0:
        for line in (named.stdout or "").splitlines():
            text = line.strip().lower()
            if text:
                names.add(text)
                if "\\" in text:
                    names.add(text.rsplit("\\", 1)[-1])
    for key in ("USERDOMAIN", "USERNAME"):
        value = str(os.environ.get(key) or "").strip().lower()
        if value:
            names.add(value)
    user = str(os.environ.get("USERNAME") or "").strip().lower()
    domain = str(os.environ.get("USERDOMAIN") or "").strip().lower()
    if user and domain:
        names.add(f"{domain}\\{user}")
    _identity = {"grant": grant, "names": names}
    return _identity


def _permission(path: Path) -> str:
    """``F`` for a file; the inheritable form for a directory.

    A directory hands its entries down, so an owner's grant that leaves out ``(OI)(CI)`` protects
    the directory alone and every file created inside it afterwards falls back on whatever the
    generic security descriptor supplies. That is the arrangement that made ``admin.json`` readable
    by ``BUILTIN\\Users`` in the first place, so the grant has to reach the children too.
    """
    return "(OI)(CI)F" if path.is_dir() else "F"


def _reset(path: Path) -> None:
    """Put the inherited ACL back, then make sure *someone* is left holding the file.

    This is the recovery path, so it is allowed to fail quietly -- but it may not fail
    *open*. ``icacls /reset`` alone is not enough: when a file's entries are explicit rather
    than inherited -- which is what everything inside a directory looks like once that
    directory has had its own inheritance stripped -- resetting to the parent's inherited
    values produces an empty DACL, and an empty DACL shuts out the owner as thoroughly as it
    shuts out an attacker. The owner is therefore granted access again explicitly, after the
    reset and before inheritance is switched back on.
    """
    _run(["icacls", str(path), "/reset", "/q"])
    who = _identity_for()
    if who is not None:
        _run(["icacls", str(path), "/grant:r", f"{who['grant']}:{_permission(path)}", "/q"])
    _run(["icacls", str(path), "/inheritance:e", "/q"])


def _spell_for_removal(entry: str) -> str:
    """How to hand one displayed access entry back to ``icacls /remove:g``.

    The list is read off ``icacls``'s own output, so a principal it could not map comes back
    as a bare ``S-1-…`` string; that spelling only means a SID when it is prefixed with ``*``.
    """
    return f"*{entry}" if entry.startswith("s-") else entry


def _principal(path: Path, line: str) -> str:
    """The account part of one ``icacls`` line, lowercased.

    ``icacls`` prints the path once and then indents every further entry, so the first
    line has to lose its path before the account can be read off it.
    """
    text = line.strip()
    prefix = str(path).strip().lower()
    if text.lower().startswith(prefix):
        text = text[len(prefix) :]
    return text.rsplit(":(", 1)[0].strip().lower()


def _entries(path: Path) -> list[str] | None:
    """The access entries ``icacls`` reports for ``path``.

    An empty list and ``None`` are different facts, and the difference is the whole point of
    this function. ``[]`` means the tool read the file and found nothing in its access list --
    which is not "protected", it is "unopenable". ``None`` means it said something this code
    will not interpret. Treating the first as the second is how a tightening that locked the
    owner out got reported as a success.
    """
    done = _run(["icacls", str(path)])
    if done is None or done.returncode != 0:
        return None
    text = done.stdout or ""
    rows = [
        line
        for line in text.splitlines()
        if ":(" in line and "Successfully processed" not in line
    ]
    if rows:
        return [_principal(path, line) for line in rows]
    echoed = any(
        line.strip().lower().startswith(str(path).strip().lower())
        for line in text.splitlines()
    )
    return [] if echoed else None


def _owner_only(path: Path) -> bool | None:
    who = _identity_for()
    if who is None:
        return None
    entries = _entries(path)
    if not entries:
        return None
    return all(entry in who["names"] for entry in entries)


def _still_usable(path: Path) -> bool:
    """Can we still reach what we just tightened? A directory and a file differ only here."""
    try:
        if path.is_dir():
            next(iter(path.iterdir()), None)
        else:
            path.read_bytes()
    except OSError:
        return False
    return True


def _failed(path: Path, why: str) -> str:
    """Undo, prove the undo worked, and report the protection as not held."""
    _reset(path)
    if not _still_usable(path):
        return f"unusable (the recovery after {why} did not restore access either)"
    return f"inherited ({why})"


def _apply_windows_acl(path: Path) -> str:
    who = _identity_for()
    if who is None:
        return "inherited (no account identifier available)"
    granted = _run(
        ["icacls", str(path), "/grant:r", f"{who['grant']}:{_permission(path)}", "/q"]
    )
    if granted is None or granted.returncode != 0:
        return "inherited (icacls refused the grant)"
    pruned = _run(["icacls", str(path), "/inheritance:r", "/q"])
    if pruned is None or pruned.returncode != 0:
        return "inherited (icacls refused to drop inherited entries)"
    entries = _entries(path)
    if entries == []:
        # Stripping inheritance emptied the list: the grant did not land where it was read
        # back from. Nobody can open the path, so put it back before anything else notices.
        return _failed(path, "the tightened path kept no access entry at all")
    if entries is not None:
        others = [entry for entry in entries if entry not in who["names"]]
        if others:
            # Every one of these is an explicit entry, so ``/inheritance:r`` could not reach
            # it and ``/reset`` would take the owner down with it. ``/remove:g`` names them.
            removed = _run(
                ["icacls", str(path), "/remove:g", *(_spell_for_removal(e) for e in others), "/q"]
            )
            if removed is None or removed.returncode != 0:
                return _failed(path, "icacls refused to remove another principal's entry")
            entries = _entries(path)
            if entries == []:
                return _failed(path, "the removal left no access entry at all")
    if entries is None:
        if not _still_usable(path):
            return _failed(path, "the entry list could not be read back and the path is unreadable")
        return "owner-only (granted; the entry list could not be read back)"
    if not _still_usable(path):
        return _failed(path, "the tightened path could not be read back")
    if all(entry in who["names"] for entry in entries):
        return "owner-only"
    return _failed(path, "another principal kept access")


# -- the public surface -----------------------------------------------------


def is_protected(report: str) -> bool:
    """Whether a :func:`protect` report says the path is ours alone.

    One function, so a caller never compares phrases by hand and gets the Windows
    spelling right and the POSIX one wrong. An unreadable-but-asserted report counts: the
    grant succeeded, and this platform cannot see further than the tool allowed. Both POSIX
    modes count -- ``0600`` for a file, ``0700`` for a directory -- because the number that is
    wrong for one is broken for the other.
    """
    text = str(report or "")
    return text.startswith(
        ("owner-only", "mode 0600", "mode 0700")
    )


def protect(path: Path) -> str:
    """Restrict ``path`` to its owner as far as this platform allows, and say what happened.

    The return value is a short reportable phrase -- never a secret, never an exception.
    It is what ``admin status`` prints and what a test asserts on.
    """
    if _WINDOWS:
        return _apply_windows_acl(Path(path))
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        return f"mode unchanged (chmod failed: {exc.strerror or exc})"
    return "mode 0600"


def protect_directory(path: Path) -> str:
    """Narrow a directory that holds secrets, and hand the grant down to what lands in it.

    One difference from :func:`protect` is not cosmetic: on POSIX a directory needs the traverse
    bit, so the mode is 0700 rather than 0600. A directory at 0600 cannot be entered -- the mode
    that protects a file would break the path every later write goes through. On NTFS the same
    care goes to ``(OI)(CI)``, which is what makes the grant reach new children at all.

    Only *narrowing* is done here; nothing deletes an entry a directory already had beyond the
    inheritance strip, and the read-back rules of :func:`protect` apply unchanged.
    """
    path = Path(path)
    if _WINDOWS:
        return _apply_windows_acl(path)
    try:
        os.chmod(path, 0o700)
    except OSError as exc:
        return f"mode unchanged (chmod failed: {exc.strerror or exc})"
    return "mode 0700"


def acl_state(path: Path) -> str:
    """What protects this file right now. Safe to print; never a value from the file."""
    path = Path(path)
    if not path.exists():
        return "absent"
    if not _WINDOWS:
        try:
            return f"mode {os.stat(path).st_mode & 0o777:04o}"
        except OSError as exc:
            return f"unreadable ({exc.strerror or exc})"
    if _entries(path) == []:
        # The one state that is worse than world-readable, said plainly: nobody can open this,
        # including the account that is trying to log in.
        return "unreachable (its access list holds no entry at all)"
    state = _owner_only(path)
    if state is True:
        return "owner-only"
    if state is False:
        return "inherited from its directory"
    return "unknown (icacls unavailable)"


def _discard(path: Path) -> None:
    """Remove a half-written temporary, restoring its access first if that is what failed.

    A ``.part`` file left behind with an empty access list is worse than no file: it sits in
    the credential directory, it cannot be read or deleted through the normal path, and every
    later ``admin protect`` sweep trips over it. So the failure path puts the recovery ACL on
    it before trying again, and stays quiet if even that fails -- the caller is already
    raising the error that matters.
    """
    try:
        path.unlink()
        return
    except FileNotFoundError:
        return
    except OSError:
        pass
    _reset(path)
    try:
        path.unlink()
    except OSError:
        pass


def write_private(path: Path, text: str) -> str:
    """Write ``text`` to ``path`` atomically, protected before the bytes exist.

    Returns the protection report from :func:`protect`. Callers keep their own shape --
    this owns only the file operation, so the credential writers share one answer to "how
    is this file kept private" instead of keeping three.

    A directory this call has to create is narrowed first: a credential file that is
    owner-only inside a directory ``BUILTIN\\Users`` may write into is still a file any other
    local account can delete, and deleting ``admin.json`` is its own way to take the panel
    down. An existing directory is left as it is, because changing the access on something
    that is already there is :func:`protect`'s job, or ``admin protect``'s, not a side effect
    of an ordinary write.

    A protection step that goes wrong is raised out of, not swallowed: the caller's existing
    file is still intact at that point, because the write never left the temporary.
    """
    path = Path(path)
    parent = path.parent
    fresh = not parent.is_dir()
    parent.mkdir(parents=True, exist_ok=True)
    if fresh:
        protect_directory(parent)
    temporary = path.with_name(path.name + ".part")
    try:
        if _WINDOWS:
            temporary.write_text("", encoding="utf-8")
            protect(temporary)
            temporary.write_text(text, encoding="utf-8")
        else:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(text)
        os.replace(temporary, path)
    except OSError:
        _discard(temporary)
        raise
    return protect(path)


def write_private_json(path: Path, payload: Any) -> str:
    return write_private(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
