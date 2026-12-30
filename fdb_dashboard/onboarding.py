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

from . import core, demo, i18n, results
from .core import Unavailable

FIELDS = ("name", "email", "email2", "city", "region", "country", "place")
FLAGS = ("reply_only", "accept_policy", "setup")
LONGEST = 200
LONGEST_EMAILS = 2000
LOCKED = "profile.locked"
UNITED_STATES = "United States"


def places() -> list[dict[str, str]]:
    groups = {key: name for name, keys in commands.BROKER_REGIONS.items() for key in keys}
    groups.update(dict.fromkeys(laws.US_PLACES, UNITED_STATES))
    translated = {
        UNITED_STATES: i18n.t("place.united_states"),
        "Europe": i18n.t("place.europe"),
        "Asia": i18n.t("place.asia"),
        "Elsewhere": i18n.t("place.elsewhere"),
    }
    found = [
        {
            "id": key,
            "label": label,
            "group": translated.get(groups.get(key, "Elsewhere"), groups.get(key, "Elsewhere")),
        }
        for key, (label, _) in laws.PLACES.items()
    ]
    order = [
        translated[UNITED_STATES],
        *[translated.get(name, name) for name in sorted(commands.BROKER_REGIONS)],
        translated["Elsewhere"],
    ]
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
            raise Unavailable("profile.shorter", 400, field=key)
        values[key] = value.strip()
    for key in FLAGS:
        value = body.get(key, False)
        if not isinstance(value, bool):
            raise Unavailable.invalid()
        values[key] = value
    if values["place"] not in laws.PLACES:
        raise Unavailable("profile.place", 400)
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
            text = text.removeprefix(regions.CHECK).strip() + i18n.t("profile.choose_place")
        raise Unavailable(text, 400) from None


def _load(state: dict[str, Any]) -> tuple[int | None, str]:
    if demo.active():
        return None, ""
    try:
        roster.load_brokers(state)
    except Exception as problem:  # noqa: BLE001 - the profile is saved either way
        print(f"Loading brokers failed: {type(problem).__name__}", flush=True)
        return None, i18n.t("profile.load_failed")
    return len(regions.available(state)), ""


def _checked(old: dict[str, Any], values: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    if old and values["setup"]:
        raise Unavailable("profile.already", 409)
    if not old and not values["accept_policy"]:
        raise Unavailable("error.accept_policy", 400)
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
        notes.append(i18n.t("profile.rewritten", count=rewritten))
    if discarded:
        notes.append(i18n.t("profile.discarded", count=discarded))
    if brokers is not None:
        notes.append(i18n.t("profile.brokers", count=brokers))
    if problem:
        notes.append(problem)
    if regions.region(profile):
        notes.append(results.regional())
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
            "message": i18n.t("profile.saved") if old else i18n.t("profile.created"),
            "rewritten": len(rewritten),
            "notes": _notes(profile, len(rewritten), discarded, brokers, problem_text),
        }
