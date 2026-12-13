"""Set up and run the localhost-only admin panel.

    lexbrief-admin setup --id editor
    lexbrief-admin serve
    lexbrief-admin reset-password
    lexbrief-admin status
    lexbrief-admin protect

The password is typed at a prompt, never passed on the command line, so it does
not end up in shell history. TOTP is optional but recommended: the setup command
prints a secret and an otpauth:// URI for any authenticator app.

``protect`` is the one command that changes something other than a password, and the
only thing it changes is who else may read ``data\\admin`` -- see
:mod:`lexbrief.privatefile`. Its ``--parent`` goes one level up to ``data`` itself, which
is a bigger action: a folder's own access list cannot stop a deletion by an account that
may write to the folder above it, and ``data`` holds the database and the backups too.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path
from typing import Sequence

from lexbrief import __version__, privatefile
from lexbrief.admin import auth
from lexbrief.config import Settings

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_FAILED = 1


def _prompt_password() -> str:
    first = getpass.getpass(f"Password (at least {auth.MIN_PASSWORD_LENGTH} characters): ")
    second = getpass.getpass("Repeat password: ")
    if first != second:
        raise auth.AuthError("passwords do not match")
    return first


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-admin",
        description="Local review panel, single super-admin, 127.0.0.1 only.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    setup = sub.add_parser("setup", help="create the one admin account")
    setup.add_argument("--id", required=True, help="the super-admin id")
    setup.add_argument("--no-totp", action="store_true", help="password only")
    setup.add_argument(
        "--force", action="store_true", help="replace an existing admin account"
    )

    sub.add_parser("serve", help="run the panel on 127.0.0.1").add_argument(
        "--port", type=int, default=None, help="override LEXBRIEF_ADMIN_PORT"
    )
    sub.add_parser("reset-password", help="set a new password for the existing admin")
    sub.add_parser(
        "protect",
        help="tighten the credential files on disk to this account alone",
    ).add_argument(
        "--parent",
        action="store_true",
        help="also tighten the directory holding the credential folder, which covers the database",
    )
    status = sub.add_parser("status", help="configuration and lockout state")
    status.add_argument("--json", action="store_true")
    return parser


def _cmd_setup(args: argparse.Namespace, settings: Settings) -> int:
    existing = auth.load_credentials(settings)
    if existing is not None and not args.force:
        print(
            f"lexbrief-admin: admin '{existing['admin_id']}' already exists; "
            "use --force to replace it or reset-password to change the password",
            file=sys.stderr,
        )
        return EXIT_USAGE
    problem = auth.credential_problem(settings)
    if problem and not args.force:
        # Unusable is not absent. `setup` writes a new admin id and a new TOTP
        # secret, and the secret was printed exactly once -- so an owner who
        # follows "no admin is configured" into setup destroys the one thing
        # their authenticator app still holds. Refuse, and say what to do instead.
        path = auth.credentials_path(settings)
        print(f"lexbrief-admin: {path} exists but {problem}.", file=sys.stderr)
        print(
            "            Not replacing it: setup would write a new admin id and a new",
            file=sys.stderr,
        )
        print(
            "            authenticator secret, and the old secret is not shown again.",
            file=sys.stderr,
        )
        print(
            "            Repair or restore the file by hand -- database backups under",
            file=sys.stderr,
        )
        print(
            "            data\\backups do not contain it, so this file is the only copy;",
            file=sys.stderr,
        )
        print("            setup --force overrides this refusal and enrols a new secret.",
              file=sys.stderr)
        return EXIT_USAGE
    try:
        password = _prompt_password()
        secret = "" if args.no_totp else auth.new_totp_secret()
        payload = auth.create_admin(settings, args.id, password, totp_secret=secret)
    except auth.AuthError as exc:
        print(f"lexbrief-admin: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"admin '{payload['admin_id']}' created at {auth.credentials_path(settings)}")
    if secret:
        print("")
        print("Add this to an authenticator app now; it is not shown again:")
        print(f"  secret: {secret}")
        print(f"  uri:    {auth.provisioning_uri(secret, payload['admin_id'])}")
        print("")
        print("The next login asks for the six-digit code.")
    print("Start the panel with: scripts\\admin.cmd serve")
    return EXIT_OK


def _cmd_reset(args: argparse.Namespace, settings: Settings) -> int:
    try:
        password = _prompt_password()
        auth.set_password(settings, password)
    except auth.AuthError as exc:
        print(f"lexbrief-admin: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print("password updated; failed-login lockout cleared")
    return EXIT_OK


def _cmd_status(args: argparse.Namespace, settings: Settings) -> int:
    payload = auth.load_credentials(settings)
    lock = auth.lock_status(settings)
    locked_for = lock["remaining"]
    result = {
        "configured": payload is not None,
        "admin_id": payload.get("admin_id") if payload else None,
        "totp_enabled": bool(payload and payload.get("totp_secret")),
        "locked_for_seconds": locked_for,
        "ignored_lockout_seconds": lock["discarded"],
        "machine_clock_utc": auth.machine_clock(),
        "credential_problem": auth.credential_problem(settings),
        "credentials_path": str(auth.credentials_path(settings)),
        "credential_access": privatefile.acl_state(auth.credentials_path(settings)),
        "admin_root": str(settings.admin_root),
        "admin_root_access": privatefile.acl_state(settings.admin_root),
        "credentials_parent": str(Path(settings.admin_root).parent),
        "parent_access": privatefile.acl_state(Path(settings.admin_root).parent),
        "bind": f"127.0.0.1:{settings.admin_port}",
    }
    if args.json:
        print(json.dumps(result, indent=2))
        return EXIT_OK
    if not payload:
        if result["credential_problem"]:
            # Exists but unusable is the dangerous answer: the other branch tells
            # the owner to run setup, which would replace this file.
            print(
                f"credentials {result['credentials_path']} exists but "
                f"{result['credential_problem']}"
            )
            print("            setup refused: it replaces the admin id and its authenticator")
            print("            secret. Repair the file, or use setup --force knowingly.")
            print(f"bind        {result['bind']}")
            return EXIT_OK
        print("no admin configured; run: scripts\\admin.cmd setup --id <name>")
        return EXIT_OK
    print(f"admin       {payload['admin_id']}")
    print(f"TOTP        {'enabled' if result['totp_enabled'] else 'disabled'}")
    print(f"locked      {'yes, ' + str(locked_for) + 's' if locked_for else 'no'}")
    print(f"clock       reads {result['machine_clock_utc']}")
    if lock["discarded"]:
        print(
            f"skew        a stored lockout of {lock['discarded']}s was ignored: no honest clock"
        )
        print("            still holds a lock that long, so the machine clock has moved.")
        print("            Authenticator codes fail until it is corrected -- docs\\RUNBOOK.md.")
    print(f"bind        {result['bind']}")
    print(f"credentials {result['credentials_path']}")
    for label, state, verb in (
        ("access", result["credential_access"], "protect"),
        ("directory", result["admin_root_access"], "protect"),
        ("parent", result["parent_access"], "protect --parent"),
    ):
        print(f"{label:12}{state}", end="")
        if privatefile.is_protected(state):
            print()
            continue
        print(r"  -- run: scripts\admin.cmd " + verb)
    if not privatefile.is_protected(result["parent_access"]):
        # Why a third line is worth reading: the credential folder's own access list cannot
        # stop an account that may write to the folder above it from deleting the folder,
        # and deleting admin.json is as final as reading it would be. The parent is a
        # bigger action than the folder, so it stays opt-in rather than swept in here.
        print(
            f"            {result['credentials_parent']} accepts writes from other accounts, and a"
        )
        print("            folder that accepts writes can be deleted however tight its own list")
        print("            is. The same folder holds the database and the backups, so tightening")
        print("            it is a named choice -- scripts\\admin.cmd protect --parent.")
    return EXIT_OK


def _cmd_protect(args: argparse.Namespace, settings: Settings) -> int:
    """Tighten the credential directory and everything in it to this account.

    Files written from now on are protected by :mod:`lexbrief.privatefile` as they are
    created. This is for the ones that already exist -- an install set up before that
    module, or a credential file copied in by hand. It is a deliberate press rather than
    something ``status`` does on the side, because a read that changes an access control
    list is exactly the class of surprise task #48 left behind.
    """
    root = Path(settings.admin_root)
    if not root.is_dir():
        print(f"protect   {root} absent -- nothing to tighten, and new files are protected")
        return EXIT_OK
    parent = root.parent
    targets = [root] + sorted(
        item for item in root.iterdir() if item.is_file() and item.suffix == ".json"
    )
    if getattr(args, "parent", False):
        targets.append(parent)
    weak = 0
    for target in targets:
        # A directory needs the inheritable grant, and on POSIX the traversable mode: 0600 on
        # a folder is not tight security, it is a path nothing can enter -- including this
        # program's own next write.
        report = (
            privatefile.protect_directory(target) if target.is_dir() else privatefile.protect(target)
        )
        if target == root:
            label = "credential directory"
        elif target == parent:
            label = "directory above"
        else:
            label = target.name
        print(f"protect   {label:22} {report}")
        if not privatefile.is_protected(report):
            weak += 1
    if weak:
        print(
            f"lexbrief-admin: {weak} path(s) are still reachable by another principal."
            "\n            On Windows the owner is still the only account with a password,"
            "\n            so this limits what a second account or a service can read."
        )
        return EXIT_FAILED
    if not getattr(args, "parent", False) and not privatefile.is_protected(
        privatefile.acl_state(parent)
    ):
        # Advisory, not a failure: this run did what it was told, and the wider folder was
        # not on the list it was given.
        print(
            f"protect   {parent} is left as you set it -- accounts that may write there may"
        )
        print("          also delete the folder above. Add --parent to tighten it as well,")
        print("          which covers the database and the backups too.")
    print("protect   every credential path is reachable only by this account")
    return EXIT_OK


def _cmd_serve(args: argparse.Namespace, settings: Settings) -> int:
    from lexbrief.admin.panel import serve

    if auth.load_credentials(settings) is None:
        problem = auth.credential_problem(settings)
        if problem:
            print(
                f"lexbrief-admin: {auth.credentials_path(settings)} exists but {problem}.",
                file=sys.stderr,
            )
            print(
                "lexbrief-admin: not serving -- setup would replace the authenticator "
                "secret in that file",
                file=sys.stderr,
            )
        else:
            print(
                "lexbrief-admin: no admin configured; run "
                "scripts\\admin.cmd setup --id <name>",
                file=sys.stderr,
            )
        return EXIT_USAGE
    port = args.port or settings.admin_port
    print(f"LexBrief admin on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        serve(settings, port=port)
    except KeyboardInterrupt:
        print("\nstopped")
    return EXIT_OK


def _configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (LookupError, ValueError, OSError):
            pass


def main(argv: Sequence[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    if args.command == "setup":
        return _cmd_setup(args, settings)
    if args.command == "reset-password":
        return _cmd_reset(args, settings)
    if args.command == "protect":
        return _cmd_protect(args, settings)
    if args.command == "status":
        return _cmd_status(args, settings)
    if args.command == "serve":
        return _cmd_serve(args, settings)
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
