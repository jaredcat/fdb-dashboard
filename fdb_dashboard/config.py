"""People, their data directories and who may see them."""

import json
import os
import re
from pathlib import Path
from typing import Any, cast

RESERVED = {"api", "assets", "login", "logout", "health", "actions", "favicon.ico", "internal"}


def people() -> dict[str, dict[str, Any]]:
    path = os.environ.get("FDB_DASHBOARD_CONFIG")
    raw = os.environ.get("FDB_DASHBOARD_PEOPLE")
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    elif raw:
        data = json.loads(raw)
    else:
        home = os.environ.get("FDB_HOME") or str(Path.home() / ".fuck_data_brokers")
        data = {"me": {"home": home}}
    if not isinstance(data, dict) or not data:
        raise ValueError("Configure at least one person.")
    result: dict[str, dict[str, Any]] = {}
    homes: set[str] = set()
    for slug, entry in cast("dict[str, Any]", data).items():
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", slug)
            or slug in RESERVED
            or not isinstance(entry, dict)
        ):
            raise ValueError(f"Invalid person configuration: {slug}")
        entry = cast("dict[str, Any]", entry)
        home = entry.get("home")
        if not isinstance(home, str) or not Path(home).is_absolute():
            raise ValueError(f"An absolute home directory is required for {slug}.")
        resolved = os.path.realpath(home)
        if resolved in homes:
            raise ValueError("Each person must have a separate data directory.")
        homes.add(resolved)
        groups = entry.get("groups", [])
        if not isinstance(groups, list) or not all(
            isinstance(g, str) for g in cast("list[object]", groups)
        ):
            raise ValueError(f"groups must be a list of group names for {slug}.")
        users = entry.get("users", [] if "groups" in entry else ["*"])
        if not isinstance(users, list) or not all(
            isinstance(u, str) for u in cast("list[object]", users)
        ):
            raise ValueError(f"users must be a list of usernames for {slug}.")
        result[slug] = {
            "home": home,
            "name": entry.get("name") or slug,
            "users": users,
            "groups": groups,
        }
    return result


def slug_for_current_home() -> str | None:
    home = os.environ.get("FDB_HOME") or str(Path.home() / ".fuck_data_brokers")
    for slug, person in people().items():
        if os.path.realpath(person["home"]) == os.path.realpath(home):
            return slug
    return None


def dashboard_url() -> str:
    base = os.environ.get("FDB_DASHBOARD_URL", "").rstrip("/")
    if not base:
        return ""
    slug = slug_for_current_home()
    if not slug:
        raise ValueError("The current data directory is not configured for the dashboard.")
    return f"{base}/{slug}"


def cli_name() -> str:
    return os.environ.get("FDB_CLI", "fdb-dashboard")
