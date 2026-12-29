"""The one way into upstream: a person's data directory, locked.

Upstream keeps FDB_HOME in the environment and its lock depth in a module
global, so only one thread at a time may be inside it.
"""

import contextlib
import json
import os
import threading
from collections.abc import Generator
from email.message import Message
from pathlib import Path
from typing import Any, Self

from fuck_data_brokers import errors, mailsettings, storage, vault

from . import config

_lock = threading.RLock()
_keychain = vault.access
_instance_secret: str | None = None
_depth = 0
SECRETS = ("FDB_GMAIL_CLIENT_SECRET", "FDB_GMAIL_ACCESS_TOKEN", "FDB_GRAPH_ACCESS_TOKEN")


class Unavailable(Exception):  # noqa: N818 - reads as the HTTP status
    def __init__(self, message: str, status: int = 410, **params: object) -> None:
        super().__init__(message)
        self.status = status
        self.params = params

    def __str__(self) -> str:
        from . import i18n

        return i18n.t(super().__str__(), **self.params)

    @classmethod
    def invalid(cls) -> Self:
        return cls("error.invalid", 400)

    @classmethod
    def not_found(cls) -> Self:
        return cls("error.not_found", 404)


def cookie(headers: Message, name: str) -> str:
    """One cookie's value. Another site's malformed cookie must not hide ours."""
    found = ""
    for part in headers.get("Cookie", "").split(";"):
        key, _, value = part.strip().partition("=")
        if key == name:
            found = value.strip().strip('"')
    return found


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
        # Replacing settings saves the new credential before clearing the old one.
        if data.get("account") not in (None, key):
            return value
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


def instance_gmail_secret() -> str:
    """The shared Gmail client secret, even inside a person's data where it is hidden."""
    with _lock:
        if _depth:
            return _instance_secret or ""
        return os.environ.get("FDB_GMAIL_CLIENT_SECRET", "")


def gmail_client() -> tuple[str, str]:
    """The shared Gmail client's ID and secret, from the environment or saved by an admin."""
    client_id = os.environ.get("FDB_GMAIL_CLIENT_ID", "").strip()
    if client_id:
        return client_id, instance_gmail_secret().strip()
    stored = config.oauth_client("gmail")
    return stored.get("client_id", ""), stored.get("client_secret", "")


def _load_client_secret() -> None:
    data = read_credentials()
    client_id, secret = gmail_client()
    if os.environ.get("FDB_GMAIL_CLIENT_ID", "").strip():
        os.environ.pop("FDB_GMAIL_CLIENT_SECRET", None)
    if not client_id and not data.get("client_secret"):
        return
    try:
        settings = mailsettings.load()
    except errors.Oops:
        return  # The mailbox step reports unreadable settings and can clear them.
    if (
        client_id
        and secret
        and settings.get("transport") == "gmail"
        and settings.get("client_id") == client_id
    ):
        os.environ["FDB_GMAIL_CLIENT_SECRET"] = secret
    if not data.get("client_secret"):
        return
    if not settings or settings.get("client_id") == data.get("client_id"):
        os.environ["FDB_GMAIL_CLIENT_SECRET"] = data["client_secret"]


@contextlib.contextmanager
def person(home: str | Path | None = None, shared: bool = False) -> Generator[None]:
    """Hold the process and upstream locks with FDB_HOME set to home.

    shared=True means other people use this process, so secrets from the
    environment must not follow into their data. The Gmail client secret is
    the exception for people who use this instance's shared Gmail client.
    """
    global _instance_secret, _depth
    with _lock:
        saved = {name: os.environ.get(name) for name in ("FDB_HOME", *SECRETS)}
        if not _depth:
            _instance_secret = saved["FDB_GMAIL_CLIENT_SECRET"]
        _depth += 1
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
            _depth -= 1
            if not _depth:
                _instance_secret = None
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
