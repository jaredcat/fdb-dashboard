"""Push alerts to ntfy, Gotify, or a webhook. Each person has their own target."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, cast

from fuck_data_brokers import storage

from . import config, core, demo, digest, i18n
from .core import Unavailable

FILE = "notify.json"
TRANSPORTS = ("", "ntfy", "gotify", "webhook")
PERSON_EVENTS = ("mailbox_expired", "actionable_reply", "job_failed", "run_summary")
OPERATOR_EVENTS = ("loop_failed", "startup_error")
DEFAULTS: dict[str, Any] = {
    "transport": "",
    "url": "",
    "topic": "",
    "token": "",
    "events": dict.fromkeys(PERSON_EVENTS, True),
    "notified_scan_error": False,
    "notified_action_keys": None,
}


def load() -> dict[str, Any]:
    path = storage.record_file(FILE)
    data = dict(DEFAULTS)
    data["events"] = dict.fromkeys(PERSON_EVENTS, True)
    if path.exists():
        stored = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            stored = cast(dict[str, Any], stored)
            data.update(stored)
            events = stored.get("events")
            merged = dict.fromkeys(PERSON_EVENTS, True)
            if isinstance(events, dict):
                for name in PERSON_EVENTS:
                    if name in events:
                        merged[name] = events[name] is True
            data["events"] = merged
    return data


def save(data: dict[str, Any]) -> None:
    core.write_private(storage.record_file(FILE), data)


def view() -> dict[str, Any]:
    data = load()
    return {
        "transport": data.get("transport") or "",
        "url": data.get("url") or "",
        "topic": data.get("topic") or "",
        "token_set": bool(data.get("token")),
        "events": {name: data["events"].get(name) is True for name in PERSON_EVENTS},
    }


def blank() -> dict[str, Any]:
    return {
        "transport": "",
        "url": "",
        "topic": "",
        "token_set": False,
        "events": dict.fromkeys(PERSON_EVENTS, True),
    }


def check_events(body: dict[str, Any], names: tuple[str, ...]) -> dict[str, bool]:
    raw = body.get("events")
    if not isinstance(raw, dict):
        raise Unavailable.invalid()
    events = cast(dict[str, Any], raw)
    if set(events) - set(names):
        raise Unavailable.invalid()
    result: dict[str, bool] = {}
    for name in names:
        value = events.get(name, True)
        if not isinstance(value, bool):
            raise Unavailable.invalid()
        result[name] = value
    return result


def _transport(value: object) -> str:
    if not isinstance(value, str) or value not in TRANSPORTS:
        raise Unavailable("notify.transport", 400)
    return value


def _text(body: dict[str, Any], name: str, most: int) -> str:
    value = body.get(name, "")
    if not isinstance(value, str) or len(value) > most:
        raise Unavailable.invalid()
    return value.strip()


def check_url(value: str, *, webhook: bool) -> str:
    if not value:
        return ""
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in ("https", "http") or not parsed.netloc or parsed.username:
        raise Unavailable("notify.url", 400)
    if not webhook and (parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise Unavailable("notify.url_path", 400)
    return value.rstrip("/") if not webhook else value


def save_settings(body: dict[str, Any]) -> dict[str, Any]:
    allowed = {"transport", "url", "topic", "token", "events"}
    if set(body) - allowed:
        raise Unavailable.invalid()
    current = load()
    transport = _transport(body.get("transport", ""))
    webhook = transport == "webhook"
    url = check_url(_text(body, "url", 500), webhook=webhook)
    topic = _text(body, "topic", 200)
    token = _text(body, "token", 500)
    events = check_events(body, PERSON_EVENTS)
    if transport == "ntfy" and (not url or not topic):
        raise Unavailable("notify.ntfy", 400)
    if transport == "gotify" and not url:
        raise Unavailable("notify.gotify", 400)
    if transport == "webhook" and not url:
        raise Unavailable("notify.webhook", 400)
    if not transport:
        url, topic, token = "", "", ""
    current.update(transport=transport, url=url, topic=topic, events=events)
    if token:
        current["token"] = token
    elif not transport:
        current["token"] = ""
    save(current)
    return view()


def person_target() -> dict[str, Any]:
    data = load()
    return {
        "transport": data.get("transport") or "",
        "url": data.get("url") or "",
        "topic": data.get("topic") or "",
        "token": data.get("token") or "",
        "events": {name: data["events"].get(name) is True for name in PERSON_EVENTS},
    }


def instance_events() -> dict[str, bool]:
    stored = config.saved_settings().get("notify_events", {})
    events: dict[str, bool] = dict.fromkeys(OPERATOR_EVENTS, True)
    if isinstance(stored, dict):
        for name in OPERATOR_EVENTS:
            if name in stored:
                events[name] = stored[name] is True
    return events


def instance_target() -> dict[str, Any]:
    try:
        return {
            "transport": config.notify_transport(),
            "url": config.notify_url(),
            "topic": config.notify_topic(),
            "token": config.notify_token(),
            "events": instance_events(),
        }
    except (OSError, ValueError):
        return {
            "transport": config.env_text("NOTIFY_TRANSPORT"),
            "url": config.env_text("NOTIFY_URL").rstrip("/"),
            "topic": config.env_text("NOTIFY_TOPIC"),
            "token": config.env_text("NOTIFY_TOKEN"),
            "events": dict.fromkeys(OPERATOR_EVENTS, True),
        }


def _priority(level: str) -> tuple[str, int]:
    if level == "high":
        return "high", 8
    return "default", 5


def _post(url: str, data: bytes, headers: dict[str, str]) -> None:
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")  # noqa: S310
    with urllib.request.urlopen(request, timeout=15):  # noqa: S310
        pass


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token} if token else {}


def _deliver_ntfy(url: str, topic: str, token: str, title: str, message: str, level: str) -> None:
    headers = {"Title": title, "Priority": _priority(level)[0], **_bearer(token)}
    _post(f"{url}/{urllib.parse.quote(topic, safe='')}", message.encode(), headers)


def _deliver_gotify(url: str, token: str, title: str, message: str, level: str) -> None:
    payload = json.dumps(
        {"title": title, "message": message, "priority": _priority(level)[1]}
    ).encode()
    query = urllib.parse.urlencode({"token": token}) if token else ""
    address = f"{url}/message" + (f"?{query}" if query else "")
    _post(address, payload, {"Content-Type": "application/json"})


def _deliver_webhook(
    target: dict[str, Any], title: str, message: str, event: str, slug: str
) -> None:
    token = str(target.get("token") or "")
    payload = json.dumps(
        {"event": event, "slug": slug, "title": title, "message": message}
    ).encode()
    headers = {"Content-Type": "application/json", **_bearer(token)}
    _post(str(target.get("url") or ""), payload, headers)


def _deliver(
    target: dict[str, Any], title: str, message: str, event: str, slug: str, level: str
) -> None:
    transport = str(target.get("transport") or "")
    url = str(target.get("url") or "").rstrip("/")
    token = str(target.get("token") or "")
    if transport == "ntfy":
        _deliver_ntfy(url, str(target.get("topic") or ""), token, title, message, level)
        return
    if transport == "gotify":
        _deliver_gotify(url, token, title, message, level)
        return
    if transport == "webhook":
        _deliver_webhook(target, title, message, event, slug)


def send(
    target: dict[str, Any],
    *,
    event: str,
    title: str,
    message: str,
    slug: str = "",
    priority: str = "default",
) -> None:
    """Best-effort delivery. Failures never interrupt the caller."""
    if demo.active():
        return
    events = target.get("events")
    if (
        not target.get("transport")
        or not isinstance(events, dict)
        or cast(dict[str, Any], events).get(event) is not True
    ):
        return
    try:
        _deliver(target, title, message, event, slug, priority)
    except (OSError, ValueError, TypeError) as error:
        print(f"Notification failed: {type(error).__name__}", flush=True)


def notify_person(
    event: str, title: str, message: str, *, slug: str = "", priority: str = "default"
) -> None:
    send(person_target(), event=event, title=title, message=message, slug=slug, priority=priority)


def notify_operator(event: str, title: str, message: str) -> None:
    send(instance_target(), event=event, title=title, message=message)


def mailbox_failed(message: str) -> None:
    data = load()
    if data.get("notified_scan_error"):
        return
    slug = config.slug_for_current_home() or ""
    notify_person(
        "mailbox_expired",
        i18n.t("notify.mailbox_alert"),
        i18n.display(message),
        slug=slug,
        priority="high",
    )
    data["notified_scan_error"] = True
    save(data)


def mailbox_ok() -> None:
    data = load()
    if not data.get("notified_scan_error"):
        return
    data["notified_scan_error"] = False
    save(data)


def after_scan(state: dict[str, Any], data: dict[str, Any]) -> None:
    mailbox_ok()
    collected: list[dict[str, Any]] = []
    digest.build(state, data, structured=collected)
    current = [item["key"] for item in collected if not str(item["key"]).startswith("issue-")]
    stored = load()
    previous = stored.get("notified_action_keys")
    stored["notified_action_keys"] = current
    save(stored)
    if not isinstance(previous, list):
        return
    known = {str(key) for key in cast(list[object], previous)}
    slug = config.slug_for_current_home() or ""
    for item in collected:
        key = str(item["key"])
        if key.startswith("issue-") or key in known or item.get("dismissed"):
            continue
        kind = str(item.get("kind") or "")
        notify_person(
            "actionable_reply",
            str(item.get("title") or i18n.t("notify.action_needed")),
            str(item.get("description") or i18n.t("notify.action_help")),
            slug=slug,
            priority="high" if kind == "click_link" else "default",
        )


def job_failed(message: str) -> None:
    slug = config.slug_for_current_home() or ""
    notify_person(
        "job_failed", i18n.t("notify.job_failed"), i18n.display(message), slug=slug, priority="high"
    )


def run_summary(message: str) -> None:
    slug = config.slug_for_current_home() or ""
    notify_person("run_summary", i18n.t("notify.run_finished"), message, slug=slug)


def loop_failed(name: str) -> None:
    notify_operator(
        "loop_failed",
        "Dashboard background job failed",
        f"The {name} loop stopped or raised an error. Check the server log.",
    )


def startup_error(message: str) -> None:
    notify_operator("startup_error", "Dashboard could not start", message)
