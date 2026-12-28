"""The one way into upstream: a person's data directory, locked.

Upstream keeps FDB_HOME in the environment and its lock depth in a module
global, so only one thread at a time may be inside it.
"""

import contextlib
import json
import os
import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any

from fuck_data_brokers import errors, mailsettings, storage, vault

_lock = threading.RLock()
_keychain = vault.access
SECRETS = ("FDB_GMAIL_CLIENT_SECRET", "FDB_GMAIL_ACCESS_TOKEN", "FDB_GRAPH_ACCESS_TOKEN")


class Unavailable(Exception):  # noqa: N818 - reads as the HTTP status
    def __init__(self, message: str, status: int = 410) -> None:
        super().__init__(message)
        self.status = status


def _credential_path() -> Path:
    return storage.record_file("gmail-credentials.json")


def read_credentials() -> dict[str, Any]:
    path = _credential_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_private(path: Path, value: object) -> None:
    with storage.private_output(path) as out:
        out.write(json.dumps(value, indent=1).encode())


def access(settings: dict[str, Any], action: str = "read", value: str = "") -> str | None:
    """Upstream's password manager, or a private file where there is none."""
    path = _credential_path()
    if not path.exists() and os.name == "posix" and Path("/usr/bin/security").exists():
        return _keychain(settings, action, value)  # a Mac with a Keychain
    if not path.exists() and Path("/usr/bin/secret-tool").exists():
        return _keychain(settings, action, value)
    data = read_credentials()
    key = vault.account(settings)
    if action == "save":
        data.update(account=key, refresh_token=value)
    elif action == "clear":
        data.pop("account", None)
        data.pop("refresh_token", None)
    elif action == "read":
        if data.get("account") == key and data.get("refresh_token"):
            return data["refresh_token"]
        raise errors.Oops("No saved Gmail sign-in. Run connect-gmail again.")
    else:
        raise errors.Oops("Unknown credential action.")
    write_private(path, data)
    return value


vault.access = access


def _load_client_secret():
    data = read_credentials()
    if not data.get("client_secret"):
        return
    settings = mailsettings.load()
    if not settings or settings.get("client_id") == data.get("client_id"):
        os.environ["FDB_GMAIL_CLIENT_SECRET"] = data["client_secret"]


@contextlib.contextmanager
def person(home: str | Path | None = None, shared: bool = False) -> Generator[None]:
    """Hold the process and upstream locks with FDB_HOME set to home.

    shared=True means other people use this process, so secrets from the
    environment must not follow into their data.
    """
    with _lock:
        saved = {name: os.environ.get(name) for name in ("FDB_HOME", *SECRETS)}
        try:
            if home:
                os.environ["FDB_HOME"] = str(home)
            if shared:
                for name in SECRETS:
                    os.environ.pop(name, None)
            with storage.one_at_a_time():
                _load_client_secret()
                yield
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
