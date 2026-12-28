"""Setting up and editing a person's profile from the browser."""

import os
from typing import Any

from fuck_data_brokers import (
    commands,
    errors,
    laws,
    mailsettings,
    person,
    regions,
    roster,
    storage,
    tracker,
)

from . import core, demo, results
from .core import Unavailable

FIELDS = ("name", "email", "email2", "city", "region", "country", "place")
FLAGS = ("reply_only", "accept_policy", "setup")
LONGEST = 200
LONGEST_EMAILS = 2000
LOCKED = "Disconnect this mailbox before changing its email address."


def places() -> list[dict[str, str]]:
    groups = {key: name for name, keys in commands.BROKER_REGIONS.items() for key in keys}
    groups.update(dict.fromkeys(laws.US_PLACES, "United States"))
    found = [
        {"id": key, "label": label, "group": groups.get(key, "Elsewhere")}
        for key, (label, _) in laws.PLACES.items()
    ]
    order = ["United States", *sorted(commands.BROKER_REGIONS), "Elsewhere"]
    return sorted(
        found,
        key=lambda p: (order.index(p["group"]), p["id"] == "us_other", p["label"].lower()),
    )


def _locked() -> bool:
    try:
        if mailsettings.load():
            return True
    except errors.Oops:
        return True  # unreadable settings still belong to some address
    return bool(os.environ.get("FDB_SMTP_PASS") or os.environ.get("FDB_IMAP_PASS"))


def _view(profile: dict[str, Any] | None, locked: bool) -> dict[str, Any]:
    saved = profile or {}
    return {
        "configured": bool(profile),
        "profile": {
            **{key: str(saved.get(key) or "") for key in FIELDS},
            "reply_only": saved.get("reply_only") is True,
        },
        "alias_domain": str(saved.get("alias_domain") or ""),
        "email_locked": bool(profile) and locked,
        "places": places(),
    }


def empty() -> dict[str, Any]:
    return _view(None, False)


def get() -> dict[str, Any]:
    with core.person():
        profile = storage.load().get("profile")
        return _view(profile, bool(profile) and _locked())


def check(body: dict[str, Any]) -> dict[str, Any]:
    """The fields of a profile request, before any data directory is touched."""
    if set(body) - {*FIELDS, *FLAGS}:
        raise Unavailable.invalid()
    values: dict[str, Any] = {}
    for key in FIELDS:
        value = body.get(key, "")
        most = LONGEST_EMAILS if key == "email2" else LONGEST
        if not isinstance(value, str) or len(value) > most:
            raise Unavailable(f"Enter a shorter {key}.", 400)
        values[key] = value.strip()
    for key in FLAGS:
        value = body.get(key, False)
        if not isinstance(value, bool):
            raise Unavailable.invalid()
        values[key] = value
    if values["place"] not in laws.PLACES:
        raise Unavailable("Choose where you live.", 400)
    _apply({"profile": None, "brokers": {}, "requests": {}}, values)
    return values


def _apply(state: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    old: dict[str, Any] = state.get("profile") or {}
    try:
        return person.set_profile(
            state,
            values["name"],
            values["email"],
            values["city"],
            values["region"],
            values["country"],
            values["place"],
            values["email2"],
            values["reply_only"],
            old.get("alias_domain", ""),
        )
    except errors.Oops as problem:
        text = results.plain(problem)
        if text.startswith(regions.CHECK):
            text = (
                text.removeprefix(regions.CHECK).strip()
                + " Choose that under Where you live, or change the country."
            )
        raise Unavailable(text, 400) from None


def _load(state: dict[str, Any]) -> tuple[int | None, str]:
    if demo.active():
        return None, ""
    try:
        roster.load_brokers(state)
    except Exception as problem:  # noqa: BLE001 - the profile is saved either way
        print(f"Loading brokers failed: {type(problem).__name__}", flush=True)
        return None, "The broker list could not be loaded. Use Refresh list under Brokers."
    return len(regions.available(state)), ""


def _checked(old: dict[str, Any], values: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    if old and values["setup"]:
        raise Unavailable("This profile was already set up. Reload the page.", 409)
    if not old and not values["accept_policy"]:
        raise Unavailable("Accept the f-ck_data_brokers policy to continue.", 400)
    if not old or not _locked():
        return values, False
    if values["email"].lower() != str(old.get("email", "")).lower():
        raise Unavailable(LOCKED, 409)
    return {**values, "email": old["email"]}, True


def _notes(
    profile: dict[str, Any], rewritten: int, discarded: int, brokers: int | None, problem: str
) -> list[str]:
    notes: list[str] = []
    if rewritten:
        notes.append(
            f"{rewritten} unsent request{'s' * (rewritten != 1)} now "
            f"{'carry' if rewritten != 1 else 'carries'} these details."
        )
    if discarded:
        notes.append(
            f"{discarded} unsent draft{'s' * (discarded != 1)} no longer "
            f"{'apply' if discarded != 1 else 'applies'} and "
            f"{'were' if discarded != 1 else 'was'} discarded."
        )
    if brokers is not None:
        notes.append(
            "1 broker is on your list."
            if brokers == 1
            else f"{brokers:,} brokers are on your list."
        )
    if problem:
        notes.append(problem)
    if regions.region(profile):
        notes.append(results.REGIONAL)
    if profile["place"] == "california":
        notes.append(person.DROP_TIP)
    return notes


def save(values: dict[str, Any]) -> dict[str, Any]:
    with core.person():
        state = storage.load()
        old: dict[str, Any] = dict(state.get("profile") or {})
        values, locked = _checked(old, values)
        profile = _apply(state, values)
        before = len(state["requests"])
        try:
            rewritten = tracker.redraft(state)
        except errors.Oops as problem:
            raise Unavailable(results.plain(problem), 400) from None
        discarded = before - len(state["requests"])
        storage.save(state)

        brokers, problem_text = None, ""
        left_region = bool(regions.region(old)) and not regions.region(profile)
        if not old or left_region:
            brokers, problem_text = _load(state)
            if brokers is not None:
                storage.save(state)

        return {
            **_view(profile, locked),
            "message": "Profile saved." if old else "Profile set up.",
            "rewritten": len(rewritten),
            "notes": _notes(profile, len(rewritten), discarded, brokers, problem_text),
        }
