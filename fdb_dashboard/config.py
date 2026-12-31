"""People, their data directories and who may see them."""

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, cast

from fuck_data_brokers import storage

RESERVED = {"api", "assets", "login", "logout", "health", "actions", "favicon.ico", "internal"}
# Pages of the web app that exist only with a config directory, plus the demo Admin page.
PAGES = {"admin", "invite"}
# Public pages. New people cannot take these; one who already has keeps their address.
LEGAL = ("privacy", "terms")
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
PEOPLE, USERS, INVITES, INSTANCE = "people.json", "users.json", "invites.json", "instance.json"


def demo() -> bool:
    return os.environ.get("FDB_DASHBOARD_DEMO") == "1"


def directory() -> Path | None:
    """The writable config directory, which turns on setup in the browser."""
    raw = os.environ.get("FDB_DASHBOARD_CONFIG_DIR", "").strip()
    if not raw or demo():
        return None
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError("FDB_DASHBOARD_CONFIG_DIR must be an absolute path.")
    return path


def managed() -> bool:
    return directory() is not None


def admin_enabled() -> bool:
    """The Admin page is on with a config directory, and read-only in the demo."""
    return managed() or demo()


def reserved_pages() -> set[str]:
    if managed():
        return PAGES
    return {"admin"} if demo() else set()


def data_directory() -> Path:
    raw = os.environ.get("FDB_DASHBOARD_DATA_DIR", "").strip()
    if not raw or not Path(raw).is_absolute():
        raise ValueError("Set FDB_DASHBOARD_DATA_DIR to an absolute path for new people's data.")
    return Path(raw)


def prepare() -> None:
    """Check the config and data directories before the server relies on them."""
    path = directory()
    if not path:
        return
    data = data_directory()
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        raise ValueError(f"The config directory {path} could not be created.") from None
    if not os.access(path, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError(f"The config directory {path} must be writable by user {os.geteuid()}.")
    _check_ownership(data)
    for name in (PEOPLE, USERS, INVITES, INSTANCE):
        read(name)


def _check_ownership(data: Path) -> None:
    """fuck-data-brokers only opens folders owned by the user it runs as.

    Docker on a Mac can show new folders as owned by someone else, even when
    they are writable, so make one and look.
    """
    user = os.geteuid()
    try:
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".check-", dir=data) as made:
            owner = Path(made).stat().st_uid
    except OSError:
        raise ValueError(f"The data directory {data} must be writable by user {user}.") from None
    if owner != user:
        raise ValueError(
            f"Folders made in the data directory {data} belong to user {owner}, but the dashboard "
            f"runs as user {user}. Run it as user {owner}. With Docker Compose, set FDB_UID={owner}."
        )


def read(name: str) -> dict[str, Any]:
    path = directory()
    if not path:
        return {}
    try:
        data = json.loads((path / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise ValueError(f"{name} in the config directory is not valid JSON.") from None
    if not isinstance(data, dict):
        raise ValueError(f"{name} in the config directory must hold a JSON object.")
    return cast(dict[str, Any], data)


def write(name: str, value: dict[str, Any]) -> None:
    """Replace a config file in one step, readable only by this user."""
    path = directory()
    if not path:
        raise ValueError("FDB_DASHBOARD_CONFIG_DIR is not set.")
    try:
        with storage.private_output(path / name) as out:
            out.write(json.dumps(value, indent=2).encode() + b"\n")
    except OSError:
        from . import notify

        notify.startup_error(f"The config file {name} could not be saved.")
        raise


def oauth_client(provider: str) -> dict[str, str]:
    """The mailbox sign-in client an admin saved, if any."""
    return cast(dict[str, str], read(INSTANCE).get("oauth", {}).get(provider, {}))


def people() -> dict[str, dict[str, Any]]:
    path = os.environ.get("FDB_DASHBOARD_CONFIG")
    raw = os.environ.get("FDB_DASHBOARD_PEOPLE")
    if managed():
        if path or raw:
            raise ValueError(
                "FDB_DASHBOARD_CONFIG_DIR replaces FDB_DASHBOARD_CONFIG and FDB_DASHBOARD_PEOPLE. "
                "Move the people into people.json there and unset the others."
            )
        return parse(read(PEOPLE))
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    elif raw:
        data = json.loads(raw)
    else:
        home = os.environ.get("FDB_HOME") or str(Path.home() / ".fuck_data_brokers")
        data = {"me": {"home": home}}
    if not isinstance(data, dict) or not data:
        raise ValueError("Configure at least one person.")
    return parse(cast(dict[str, Any], data))


def _names(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(name, str) for name in cast(list[object], value)
    )


def parse(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    # Without a config directory these names stay free for people who already use them.
    reserved = RESERVED | reserved_pages()
    result: dict[str, dict[str, Any]] = {}
    homes: set[str] = set()
    for slug, entry in data.items():
        if not SLUG.fullmatch(slug) or slug in reserved or not isinstance(entry, dict):
            raise ValueError(f"Invalid person configuration: {slug}")
        entry = cast(dict[str, Any], entry)
        home = entry.get("home")
        if not isinstance(home, str) or not Path(home).is_absolute():
            raise ValueError(f"An absolute home directory is required for {slug}.")
        resolved = os.path.realpath(home)
        if resolved in homes:
            raise ValueError("Each person must have a separate data directory.")
        homes.add(resolved)
        result[slug] = {"home": home, "name": entry.get("name") or slug, **_access(slug, entry)}
    return result


def _access(slug: str, entry: dict[str, Any]) -> dict[str, Any]:
    groups = entry.get("groups", [])
    if not _names(groups):
        raise ValueError(f"groups must be a list of group names for {slug}.")
    users = entry.get("users", [] if "groups" in entry else ["*"])
    if not _names(users):
        raise ValueError(f"users must be a list of usernames for {slug}.")
    return {"users": users, "groups": groups}


def slug_for_current_home() -> str | None:
    home = os.environ.get("FDB_HOME") or str(Path.home() / ".fuck_data_brokers")
    for slug, person in people().items():
        if os.path.realpath(person["home"]) == os.path.realpath(home):
            return slug
    return None


def saved_settings() -> dict[str, Any]:
    """Instance settings an administrator saved, if a config directory is in use."""
    stored = read(INSTANCE).get("settings", {})
    return cast(dict[str, Any], stored) if isinstance(stored, dict) else {}


def env_text(name: str) -> str:
    return os.environ.get(name, "").strip()


def setting(env_name: str, key: str, default: str = "") -> str:
    """Environment wins; a blank value counts as unset so Admin can fill it in."""
    return env_text(env_name) or str(saved_settings().get(key, default) or default).strip()


def public_url() -> str:
    return setting("FDB_DASHBOARD_URL", "url").rstrip("/")


def operator_name() -> str:
    return setting("FDB_DASHBOARD_OPERATOR_NAME", "operator_name")


def contact_email() -> str:
    return setting("FDB_DASHBOARD_CONTACT_EMAIL", "contact_email")


def legal(people: dict[str, Any]) -> dict[str, Any]:
    """What the public privacy and terms pages say about whoever runs this instance."""
    return {
        "operator_name": operator_name(),
        "contact_email": contact_email(),
        "taken": [page for page in LEGAL if page in people],
    }


def notify_transport() -> str:
    return setting("NOTIFY_TRANSPORT", "notify_transport")


def notify_url() -> str:
    return setting("NOTIFY_URL", "notify_url").rstrip("/")


def notify_topic() -> str:
    return setting("NOTIFY_TOPIC", "notify_topic")


def notify_token() -> str:
    return setting("NOTIFY_TOKEN", "notify_token")


def refresh_seconds() -> int:
    raw = env_text("FDB_DASHBOARD_REFRESH_SECONDS")
    if raw:
        return int(raw)
    saved = saved_settings().get("refresh_seconds", 1800)
    return saved if isinstance(saved, int) else 1800


def allow_private_mail() -> bool:
    raw = env_text("FDB_DASHBOARD_ALLOW_PRIVATE_MAIL")
    if raw:
        return raw.lower() == "true"
    return saved_settings().get("allow_private_mail") is True


def dashboard_url() -> str:
    base = public_url()
    if not base:
        return ""
    slug = slug_for_current_home()
    if not slug:
        raise ValueError("The current data directory is not configured for the dashboard.")
    return f"{base}/{slug}"


def cli_name() -> str:
    return os.environ.get("FDB_CLI", "fdb-dashboard")
