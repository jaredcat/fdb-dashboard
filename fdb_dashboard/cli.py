"""Command line: serve, demo, digest and the scheduled jobs."""

import argparse
import getpass
import json
import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fuck_data_brokers import errors, inbound, storage

from . import config, core, demo, digest, model, notify, server


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="fdb-dashboard")
    sub = top.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="run the dashboard")
    for p in (serve, sub.add_parser("demo", help="run with made-up data")):
        p.add_argument("--host")
        p.add_argument("--port", type=int)
    sub.add_parser("hash-password", help="hash a password for the users file")
    for name in (
        "digest",
        "refresh",
        "digest-to",
        "digest-done",
        "connect-gmail",
        "scheduled-digest",
    ):
        p = sub.add_parser(name)
        p.add_argument("--person")
        if name == "digest":
            p.add_argument("--send", action="store_true")
        if name == "digest-to":
            p.add_argument("address")
        if name == "digest-done":
            p.add_argument("keys", nargs="+")
        if name == "scheduled-digest":
            p.add_argument("--current", action="store_true", help=argparse.SUPPRESS)
    init = sub.add_parser("init-data", help="create a private data directory")
    init.add_argument("path")
    return top


def homes(args: argparse.Namespace, several: bool = False) -> list[tuple[str, str]]:
    """(slug, home) pairs the command applies to."""
    people = config.people()
    if args.person:
        if args.person not in people:
            raise ValueError(f"Unknown person: {args.person}")
        return [(args.person, people[args.person]["home"])]
    if getattr(args, "current", False):
        slug = config.slug_for_current_home()
        return [(slug, people[slug]["home"])] if slug else []
    if len(people) == 1:
        return [(slug, p["home"]) for slug, p in people.items()]
    if not several:
        raise ValueError("Choose a person with --person.")
    return [
        (slug, p["home"]) for slug, p in people.items() if (Path(p["home"]) / "state.json").exists()
    ]


def scheduled_digest() -> int:
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            print("Skipping scheduled digest until the profile is configured.")
            return 0
        issues: list[str] = []
        try:
            found = inbound.inbox(state)
            inbound.set_aside(state, found)
            storage.save(state)
            notify.mailbox_ok()
        except Exception as error:  # noqa: BLE001 - report it in the digest
            message = (
                f"Your mailbox was not read: {digest.clean(error)}. "
                f"If sign-in expired, run: {config.cli_name()} connect-gmail"
            )
            issues.append(message)
            notify.mailbox_failed(message)
        pending = digest.load().get("pending_run_issues", [])
        if not issues:
            pending = [i for i in pending if not i.startswith("Your mailbox was not read:")]
        issues = list(dict.fromkeys([*pending, *issues]))
        try:
            digest.run(send=True, issues=issues)
        except Exception as error:  # noqa: BLE001 - tell this person their digest failed
            print(f"Could not send the weekly digest: {digest.clean(error)}")
            notify.job_failed(f"Could not send the weekly digest: {digest.clean(error)}")
            return 1
        data = digest.load()
        data.pop("pending_run_issues", None)
        core.write_private(storage.record_file("digest.json"), data)
        notify.after_scan(storage.load(), data)
        collected: list[dict[str, Any]] = []
        digest.build(storage.load(), data, structured=collected)
        actions = sum(1 for item in collected if not item.get("dismissed"))
        notify.run_summary(f"The weekly digest was sent. {actions} action(s) need attention.")
        return 1 if issues else 0


def for_each(people: list[tuple[str, str]], work: Callable[[], int | None]) -> int:
    result = 0
    for slug, home in people:
        with core.person(home, shared=len(people) > 1):
            try:
                result = work() or result
            except (errors.Oops, core.Unavailable, ValueError) as error:
                print(f"{slug}: {error}", file=sys.stderr)
                result = 1
    return result


def init_data(path: str) -> int:
    target = Path(path)
    if not target.is_absolute():
        raise ValueError("Give an absolute path.")
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.geteuid() == 0:
        os.chown(target, 1000, 1000)
    target.chmod(0o700)
    return 0


def serve_demo(host: str | None, port: int | None) -> int:
    with tempfile.TemporaryDirectory() as root:
        root = os.path.realpath(root)
        people = demo.seed(root)
        for variable in (
            "FDB_DASHBOARD_CONFIG",
            "FDB_DASHBOARD_CONFIG_DIR",
            "FDB_DASHBOARD_DATA_DIR",
            "FDB_DASHBOARD_ADMINS",
            "FDB_DASHBOARD_USERS_FILE",
            "FDB_DASHBOARD_PASSWORD_FILE",
            "FDB_DASHBOARD_URL",
            "FDB_GMAIL_CLIENT_ID",
            "FDB_GMAIL_CLIENT_SECRET",
            "FDB_GRAPH_CLIENT_ID",
            "FDB_GRAPH_TENANT",
            "FDB_DASHBOARD_ALLOW_PRIVATE_MAIL",
        ):
            os.environ.pop(variable, None)
        os.environ.update(
            FDB_DASHBOARD_DEMO="1",
            FDB_DASHBOARD_AUTH="password",
            FDB_DASHBOARD_USERNAME="admin",
            FDB_DASHBOARD_PASSWORD="demo-password-only",  # noqa: S106 - demo data only
            FDB_DASHBOARD_PEOPLE=json.dumps(people),
            FDB_HOME=people["john"]["home"],
        )
        print("Demo login: admin / demo-password-only", flush=True)
        return server.serve(host, port)


def hash_password() -> int:
    if not sys.stdin.isatty():
        raise ValueError("Run hash-password at a terminal.")
    password = getpass.getpass("Password: ")
    if len(password) < 12 or password != getpass.getpass("Repeat password: "):
        raise ValueError("Enter the same password twice, at least 12 characters.")
    print(server.hash_password(password))
    return 0


def connect_gmail() -> int:
    from fuck_data_brokers import cli as upstream

    # The client is chosen during setup, so offer the shared secret until then.
    secret = core.instance_gmail_secret() or core.gmail_client()[1]
    if not os.environ.get("FDB_GMAIL_CLIENT_SECRET") and secret:
        os.environ["FDB_GMAIL_CLIENT_SECRET"] = secret
    result = upstream.main(["setup", "--mail", "gmail", "--remember"])
    return 0 if result is None else result


def run(args: argparse.Namespace) -> int:
    commands: dict[str, Callable[[], int]] = {
        "serve": lambda: server.serve(args.host, args.port),
        "demo": lambda: serve_demo(args.host, args.port),
        "hash-password": hash_password,
        "init-data": lambda: init_data(args.path),
        "digest": lambda: for_each(homes(args, several=True), lambda: digest.run(send=args.send)),
        "refresh": lambda: for_each(
            homes(args, several=True), lambda: print(model.refresh()["message"])
        ),
        "scheduled-digest": lambda: for_each(homes(args, several=True), scheduled_digest),
        "digest-to": lambda: for_each(homes(args), lambda: digest.set_recipient(args.address)),
        "digest-done": lambda: for_each(homes(args), lambda: digest.dismiss(args.keys)),
        "connect-gmail": lambda: for_each(homes(args), connect_gmail),
    }
    command = commands.get(args.command)
    if not command:
        raise ValueError("Unknown command.")
    return command()


def main(argv: list[str] | None = None) -> int:
    os.umask(0o077)
    top = parser()
    args = top.parse_args(argv)
    if not args.command:
        top.print_help()
        return 0
    try:
        return run(args) or 0
    except (errors.Oops, core.Unavailable, ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
