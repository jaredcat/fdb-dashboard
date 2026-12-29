"""Per-person weekly FDB and digest times, stored beside that person's data."""

import datetime
import json
import re
from pathlib import Path
from typing import Any, cast

from fuck_data_brokers import inbound, person, records, storage, tracker

from . import core, demo, digest, mailbox, notify
from .core import Unavailable

FILE = "schedule.json"
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
EDITABLE = (
    "fdb_enabled",
    "weekday",
    "time",
    "limit",
    "auto_send",
    "digest_enabled",
    "digest_delay_hours",
    "digest_weekday",
    "digest_time",
)
DEFAULTS: dict[str, Any] = {
    "fdb_enabled": False,
    "weekday": 0,
    "time": "09:00",
    "limit": 20,
    "auto_send": False,
    "digest_enabled": True,
    "digest_delay_hours": 48,
    "digest_weekday": 0,
    "digest_time": "09:00",
    "last_fdb_run": None,
    "last_digest": None,
    "last_error": "",
    "since": 0,
}


def load() -> dict[str, Any]:
    path = storage.record_file(FILE)
    data = dict(DEFAULTS)
    if path.exists():
        stored = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            stored = cast(dict[str, Any], stored)
            data.update(stored)
            if "since" not in stored:
                data["since"] = path.stat().st_mtime
    return data


def save(data: dict[str, Any]) -> None:
    core.write_private(storage.record_file(FILE), data)


def exists() -> bool:
    return storage.record_file(FILE).exists()


def _bool(body: dict[str, Any], name: str) -> bool:
    value = body.get(name)
    if not isinstance(value, bool):
        raise Unavailable.invalid()
    return value


def _int(body: dict[str, Any], name: str, least: int, most: int) -> int:
    value = body.get(name)
    if type(value) is not int or not least <= value <= most:
        raise Unavailable.invalid()
    return value


def _time(body: dict[str, Any], name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not TIME.fullmatch(value):
        raise Unavailable("Use a 24-hour time such as 09:00.", 400)
    return value


def check(body: dict[str, Any], *, auto_send: bool) -> dict[str, Any]:
    allowed = set(EDITABLE) if auto_send else set(EDITABLE) - {"auto_send"}
    if set(body) - allowed:
        raise Unavailable.invalid()
    current = load()
    updated = {
        **current,
        "fdb_enabled": _bool(body, "fdb_enabled"),
        "weekday": _int(body, "weekday", 0, 6),
        "time": _time(body, "time"),
        "limit": _int(body, "limit", 1, 100),
        "digest_enabled": _bool(body, "digest_enabled"),
        "digest_delay_hours": _int(body, "digest_delay_hours", 1, 168),
        "digest_weekday": _int(body, "digest_weekday", 0, 6),
        "digest_time": _time(body, "digest_time"),
    }
    if auto_send:
        updated["auto_send"] = _bool(body, "auto_send")
    return updated


def save_settings(body: dict[str, Any], *, auto_send: bool) -> dict[str, Any]:
    data = check(body, auto_send=auto_send)
    data["since"] = datetime.datetime.now().timestamp()
    save(data)
    return view()


def _now() -> datetime.datetime:
    return datetime.datetime.now().astimezone()


def _slot(now: datetime.datetime, weekday: int, hhmm: str) -> datetime.datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    candidate -= datetime.timedelta(days=(now.weekday() - weekday) % 7)
    if candidate > now:
        candidate -= datetime.timedelta(days=7)
    return candidate


def _due(last: object, slot: datetime.datetime, since: object = 0) -> bool:
    stamp = last if isinstance(last, (int, float)) else 0
    started = since if isinstance(since, (int, float)) else 0
    when = slot.timestamp()
    return when >= float(started) and stamp < when


def fdb_due(data: dict[str, Any], now: datetime.datetime | None = None) -> bool:
    if not data.get("fdb_enabled"):
        return False
    current = now or _now()
    return _due(
        data.get("last_fdb_run"),
        _slot(current, int(data["weekday"]), str(data["time"])),
        data.get("since"),
    )


def digest_due(data: dict[str, Any], now: datetime.datetime | None = None) -> bool:
    if not data.get("digest_enabled"):
        return False
    current = now or _now()
    last_digest = data.get("last_digest")
    if data.get("fdb_enabled"):
        last_run = data.get("last_fdb_run")
        if not isinstance(last_run, (int, float)):
            return False
        due_at = float(last_run) + int(data["digest_delay_hours"]) * 3600
        stamp = last_digest if isinstance(last_digest, (int, float)) else 0
        return current.timestamp() >= due_at and stamp < float(last_run)
    slot = _slot(current, int(data["digest_weekday"]), str(data["digest_time"]))
    return _due(last_digest, slot, data.get("since"))


def _next_weekly(
    last: object, weekday: int, hhmm: str, now: datetime.datetime, since: object = 0
) -> int:
    slot = _slot(now, weekday, hhmm)
    if _due(last, slot, since):
        return int(slot.timestamp())
    upcoming = slot + datetime.timedelta(days=7)
    started = since if isinstance(since, (int, float)) else 0
    if upcoming.timestamp() < float(started):
        upcoming += datetime.timedelta(days=7)
    return int(upcoming.timestamp())


def blank() -> dict[str, Any]:
    return view_data(dict(DEFAULTS), scheduled=False)


def view() -> dict[str, Any]:
    return view_data(load(), scheduled=exists())


def view_data(data: dict[str, Any], *, scheduled: bool) -> dict[str, Any]:
    now = _now()
    next_fdb = (
        _next_weekly(
            data.get("last_fdb_run"),
            int(data["weekday"]),
            str(data["time"]),
            now,
            data.get("since"),
        )
        if data.get("fdb_enabled")
        else None
    )
    next_digest = None
    if data.get("digest_enabled"):
        if data.get("fdb_enabled"):
            last_run = data.get("last_fdb_run")
            last_digest = data.get("last_digest")
            delay = int(data["digest_delay_hours"]) * 3600
            if isinstance(last_run, (int, float)) and (
                not isinstance(last_digest, (int, float)) or last_digest < last_run
            ):
                next_digest = int(float(last_run) + delay)
            elif next_fdb is not None:
                next_digest = next_fdb + delay
        else:
            next_digest = _next_weekly(
                data.get("last_digest"),
                int(data["digest_weekday"]),
                str(data["digest_time"]),
                now,
                data.get("since"),
            )
    zone = now.tzname() or "local time"
    return {
        **{key: data[key] for key in DEFAULTS},
        "timezone": zone,
        "weekdays": list(WEEKDAYS),
        "next_fdb": next_fdb,
        "next_digest": next_digest,
        "scheduled": scheduled,
    }


def peek(home: str) -> dict[str, Any]:
    path = Path(home) / FILE
    data = dict(DEFAULTS)
    scheduled = bool(home) and path.exists()
    if scheduled:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            stored = cast(dict[str, Any], stored)
            data.update(stored)
            if "since" not in stored:
                data["since"] = path.stat().st_mtime
    shown = view_data(data, scheduled=scheduled)
    return {
        "fdb_enabled": shown["fdb_enabled"],
        "auto_send": shown["auto_send"],
        "next_fdb": shown["next_fdb"],
        "next_digest": shown["next_digest"],
        "last_fdb_run": shown["last_fdb_run"],
        "last_digest": shown["last_digest"],
        "last_error": shown["last_error"],
        "timezone": shown["timezone"],
    }


def summary() -> dict[str, Any]:
    shown = view()
    return {
        "fdb_enabled": shown["fdb_enabled"],
        "auto_send": shown["auto_send"],
        "next_fdb": shown["next_fdb"],
        "next_digest": shown["next_digest"],
        "last_fdb_run": shown["last_fdb_run"],
        "last_digest": shown["last_digest"],
        "last_error": shown["last_error"],
        "timezone": shown["timezone"],
    }


def _record(**changes: Any) -> None:
    data = load()
    data.update(changes)
    save(data)


def run_fdb() -> None:
    data = load()
    state = storage.load()
    person.need_profile(state)
    issues: list[str] = []
    mailbox_issue = ""
    failed = False
    try:
        tracker.routine(state, int(data["limit"]), send=False, read=True)
        storage.save(state)
        if data.get("auto_send"):
            if demo.active():
                raise Unavailable("The demo never sends email.", 400)
            profile = state["profile"]
            if not mailbox.ready_to_send(profile):
                issues.append(
                    "Queued mail was not sent because the mailbox is not connected for sending."
                )
                failed = True
            else:
                allow_new = not tracker.needs_letters_warning(state)
                tracker.send_all(
                    state,
                    max(int(data["limit"]), 20),
                    interactive=False,
                    first_letters=allow_new,
                    scheduled=True,
                )
                storage.save(state)
        scanned = digest.load()
        try:
            digest.scan_mailbox(state, scanned, digest.connect(state["profile"]))
            digest.save(scanned)
            notify.after_scan(state, scanned)
        except Exception as error:  # noqa: BLE001 - the routine already finished
            mailbox_issue = f"The mailbox was not scanned: {digest.clean(error)}"
            issues.append(mailbox_issue)
            notify.mailbox_failed(mailbox_issue)
    except Exception as error:  # noqa: BLE001 - keep the weekly slot from retrying every minute
        issues.append(digest.clean(error) or type(error).__name__)
        failed = True
    summary = " ".join(issues)
    _record(last_fdb_run=datetime.datetime.now().timestamp(), last_error=summary)
    if failed:
        notify.job_failed(summary)
        return
    queued = len(list(records.unsent(storage.load())))
    collected: list[dict[str, Any]] = []
    digest.build(storage.load(), digest.load(), structured=collected)
    actions = sum(1 for item in collected if not item.get("dismissed"))
    notify.run_summary(
        f"Prepared {queued} letter(s) waiting to send. {actions} action(s) need attention."
    )


def run_digest() -> None:
    state = storage.load()
    if not state.get("profile"):
        print("Skipping scheduled digest until the profile is configured.")
        return
    issues: list[str] = []
    try:
        found = inbound.inbox(state)
        inbound.set_aside(state, found)
        storage.save(state)
        notify.mailbox_ok()
    except Exception as error:  # noqa: BLE001 - report it in the digest
        message = (
            f"Your mailbox was not read: {digest.clean(error)}. "
            f"If sign-in expired, run: {digest.CLI} connect-gmail"
        )
        issues.append(message)
        notify.mailbox_failed(message)
    pending = digest.load().get("pending_run_issues", [])
    if not issues:
        pending = [item for item in pending if not item.startswith("Your mailbox was not read:")]
    issues = list(dict.fromkeys([*pending, *issues]))
    error = ""
    try:
        digest.run(send=True, issues=issues)
        stored = digest.load()
        stored.pop("pending_run_issues", None)
        digest.save(stored)
        notify.after_scan(storage.load(), stored)
        collected: list[dict[str, Any]] = []
        digest.build(storage.load(), stored, structured=collected)
        actions = sum(1 for item in collected if not item.get("dismissed"))
        notify.run_summary(f"The weekly digest was sent. {actions} action(s) need attention.")
    except Exception as problem:  # noqa: BLE001 - tell this person their digest failed
        print(f"Could not send the weekly digest: {digest.clean(problem)}")
        error = digest.clean(problem) or type(problem).__name__
        notify.job_failed(f"Could not send the weekly digest: {error}")
    _record(
        last_digest=datetime.datetime.now().timestamp(),
        last_error=error or " ".join(issues),
    )


def tick() -> None:
    """Run this person's due jobs. Missing schedule.json means nothing is scheduled."""
    if demo.active() or not exists():
        return
    data = load()
    state = storage.load()
    if not state.get("profile"):
        return
    now = _now()
    if fdb_due(data, now):
        run_fdb()
        data = load()
    if digest_due(data, now):
        run_digest()
