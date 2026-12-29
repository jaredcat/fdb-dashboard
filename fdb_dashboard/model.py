"""What the dashboard shows, read from upstream state."""

import datetime
import time
from dataclasses import dataclass
from typing import Any

from fuck_data_brokers import (
    addresses,
    clock,
    errors,
    formcheck,
    inbound,
    person,
    records,
    regions,
    replies,
    roster,
    storage,
    tracker,
)

from . import actions, brokers, core, demo, digest, i18n, notify, outbox, results
from .core import Unavailable

REPLY_WORDS = {
    "received": "reply.received",
    "done": "reply.done",
    "no_record": "reply.no_record",
    "suppressed": "reply.suppressed",
    "delayed": "reply.delayed",
    "use_form": "reply.use_form",
    "click_link": "reply.click_link",
    "wants_id": "reply.wants_id",
    "wants_details": "reply.wants_details",
    "refused": "reply.refused",
    "moved": "reply.moved",
    "bounced": "reply.bounced",
}
STATUS_WORDS = {
    "done": "status.done",
    "no_record": "status.no_record",
    "suppressed": "status.suppressed",
    "sent": "status.sent",
    "acknowledged": "status.acknowledged",
    "form": "status.form",
    "draft": "status.draft",
}
HISTORY_WORDS = {
    "submit": "history.submit",
    "handled": "history.handled",
    "dismiss": "history.dismiss",
    "restore": "history.restore",
}
CLOSED = ("done", "no_record", "suppressed")


def empty() -> dict[str, Any]:
    return {
        "configured": False,
        "requests": [],
        "outbox": [],
        "manual_mail": True,
        "actions": [],
        "dismissed": [],
        "messages": [],
        "counts": {},
        "issues": [],
        "last_scan": None,
        "updated": time.time(),
        "language": None,
    }


def _day(stamp: float | None) -> str:
    return datetime.datetime.fromtimestamp(stamp or 0, datetime.UTC).date().isoformat()


def _messages(data: dict[str, Any]) -> list[dict[str, Any]]:
    found = [
        {
            "key": key,
            "ref": item.get("ref") or "",
            "sender": item.get("sender", ""),
            "subject": item.get("subject", ""),
            "time": item.get("time", 0),
            "kind": item.get("kind", ""),
            "summary": i18n.t(REPLY_WORDS.get(item.get("kind"), "reply.received_generic")),
        }
        for key, item in data.get("messages", {}).items()
        if not item.get("ignore")
    ]
    return sorted(found, key=lambda m: m["time"], reverse=True)


def _submitted_mail(state: dict[str, Any], key: str) -> Any:
    if key not in state.get("digest_dismissed", []):
        return False
    events = [e for e in state.get("dashboard_history", []) if e.get("key") == key]
    return not events or events[-1].get("action") == "submit"


def _history(
    state: dict[str, Any], request: dict[str, Any], messages: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    ref = request["ref"]
    events = [e for e in state.get("dashboard_history", []) if e.get("ref") == ref]
    submitted = {_day(e["time"]) for e in events if e.get("action") == "submit"}
    entries: list[dict[str, Any]] = []
    for line in request.get("log", []):
        date, _, text = line.partition("  ")
        if "form submitted" in text.lower() and date in submitted:
            continue
        entries.append({"time": 0, "date": date, "text": text, "exact": False})
    for event in events:
        entries.append(
            {
                "time": event["time"],
                "date": _day(event["time"]),
                "text": i18n.t(HISTORY_WORDS.get(event.get("action"), "history.updated")),
                "exact": True,
            }
        )
    for message in messages:
        if message["ref"] == ref:
            entries.append(
                {
                    "time": message["time"],
                    "date": _day(message["time"]),
                    "text": f"{message['summary']}: {message['subject']}",
                    "exact": True,
                    "message": message["key"],
                }
            )
    return sorted(entries, key=lambda e: (e["date"], e["time"]), reverse=True)


FORM_REPLIES = ("use_form", "click_link", "wants_details", "wants_id")
OPEN = ("sent", "acknowledged", "answered")


def _usable(state: dict[str, Any], request: dict[str, Any], broker: dict[str, Any]) -> bool:
    if not broker or broker.get("left_out") or not regions.allowed(state, request):
        return False
    if request.get("sent_at"):
        return True
    return not (roster.apps_avoided(state) and roster.is_app(request["broker"]))


def _form_problems(
    state: dict[str, Any], request: dict[str, Any], messages: list[dict[str, Any]]
) -> list[str]:
    status = request.get("state", "")
    if status == "form_blocked":
        return ["retry"]
    form = records.form_waiting(request)
    involved = (
        form
        or request.get("via") == "form"
        or bool(request.get("form_url"))
        or any(m["kind"] in FORM_REPLIES for m in messages)
    )
    blocked = any(
        m["ref"] == request["ref"] and m["label"] != "reminder" for m in state.get("mail", [])
    )
    if involved and not blocked and (form or (request.get("sent_at") and status in OPEN)):
        return [
            reason
            for reason in ("broken", "details")
            if "form_" + reason not in request.get("answers", [])
        ]
    return []


def _commands(
    state: dict[str, Any],
    request: dict[str, Any],
    broker: dict[str, Any],
    queued: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    can_submit: bool,
) -> dict[str, Any]:
    """The request actions that apply now, mirroring upstream's own checks."""
    result: dict[str, Any] = {"sent": "", "submit": False, "noid": False, "formproblem": []}
    if not _usable(state, request, broker):
        return result
    skipped = request["broker"] in state.get("skip", ())
    form = records.form_waiting(request)
    via_form = request.get("via") == "form"
    if form:
        result["submit"] = not can_submit and not skipped
    elif len(queued) == 1:
        result["sent"] = queued[0]["id"]
    result["noid"] = not skipped and (form or (via_form and request.get("state", "") in OPEN))
    if not skipped:
        result["formproblem"] = _form_problems(state, request, messages)
    return result


def _status(
    ref: str, request: dict[str, Any], messages: list[dict[str, Any]], words: dict[str, str]
) -> tuple[str, str]:
    status = request.get("state", "")
    mapped = STATUS_WORDS.get(status)
    label: str = i18n.t(mapped) if mapped else words.get(ref, str(status))
    if status == "draft":
        label = i18n.t(
            "status.form_unsubmitted" if request.get("via") == "form" else "status.email_draft"
        )
    related = [
        m
        for m in messages
        if m["ref"] == ref and m["kind"] in CLOSED and m["time"] >= (request.get("sent_at") or 0)
    ]
    if related and status not in ("done", "no_record"):
        status = related[0]["kind"]
        label = i18n.t(STATUS_WORDS[status])
    return status, label


def _category(
    state: dict[str, Any],
    request: dict[str, Any],
    broker: dict[str, Any],
    status: str,
    acting: bool,
    dismissed: bool,
) -> str:
    if acting:
        return "action"
    if status in CLOSED:
        return "completed"
    if dismissed or broker.get("left_out") or not regions.allowed(state, request):
        return "dismissed"
    return "draft" if status == "draft" else "waiting"


@dataclass(frozen=True)
class _Context:
    state: dict[str, Any]
    messages: list[dict[str, Any]]
    queued: list[dict[str, Any]]
    words: dict[str, str]
    with_action: dict[str, dict[str, Any]]
    dismissed: set[str]
    skipped: set[str]
    submittable: set[str]


def _view(context: _Context, ref: str) -> dict[str, Any]:
    state, messages = context.state, context.messages
    request = state["requests"][ref]
    broker = state.get("brokers", {}).get(request["broker"], {})
    status, label = _status(ref, request, messages, context.words)
    skipped = request["broker"] in context.skipped
    action = context.with_action.get(ref)
    category = _category(
        state, request, broker, status, action is not None, ref in context.dismissed or skipped
    )
    form = digest.safe_url(formcheck.request_form(state, request))
    note, withheld = formcheck.saved_check(state, request)
    if action is not None and action["form"]:
        form = action["form"]
    own = [m for m in messages if m["ref"] == ref]
    mine = [item for item in context.queued if item["ref"] == ref]
    submittable = ref in context.submittable
    filling = (
        category not in ("dismissed", "completed")
        and (submittable or records.form_waiting(request))
        and regions.allowed(state, request)
    )
    return {
        "ref": ref,
        "broker": digest.clean(broker.get("name") or request["broker"]),
        "website": digest.safe_url(addresses.web_address(broker.get("website", ""))),
        "status": status,
        "status_label": label[:1].upper() + label[1:],
        "category": category,
        "sent_at": request.get("sent_at"),
        "due_at": request.get("due_at"),
        "via": request.get("via") or "email",
        "form": form,
        "form_note": results.plain(note),
        "form_help": brokers.form_help(state, request, withheld) if filling else None,
        "subject": request.get("subject", ""),
        "body": "" if withheld else request.get("body", ""),
        "history": _history(state, request, messages),
        "messages": own,
        "to": broker.get("email", ""),
        "their_ref": request.get("their_ref", ""),
        "skipped": skipped,
        "queued": len(mine),
        "commands": _commands(state, request, broker, mine, own, submittable),
    }


def build(state: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    profile = person.need_profile(state)
    messages = _messages(data)
    collected: list[dict[str, Any]] = []
    digest.build(state, data, structured=collected)
    active = [a for a in collected if not a["dismissed"]]
    hidden = [a for a in collected if a["dismissed"] and not _submitted_mail(state, a["key"])]
    queued = outbox.listing(state)
    context = _Context(
        state=state,
        messages=messages,
        queued=queued,
        words=tracker.request_states(state),
        with_action={a["ref"]: a for a in active if a["ref"]},
        dismissed={a["ref"] for a in hidden if a["ref"]},
        skipped=set(state.get("skip", ())),
        submittable={a["ref"] for a in active if a["can_submit"]},
    )
    requests = [_view(context, ref) for ref in state["requests"]]

    counts = {
        name: sum(1 for r in requests if r["category"] == name)
        for name in ("action", "waiting", "completed", "dismissed", "draft")
    }
    counts.update(all=len(requests), actions=len(active), dismissed_actions=len(hidden))
    issues = list(data.get("pending_run_issues", []))
    if data.get("scan_error"):
        issues.append(data["scan_error"])
    return {
        "configured": True,
        "name": profile.get("name", ""),
        "mailbox": profile.get("email", ""),
        "requests": requests,
        "outbox": queued,
        "manual_mail": not state.get("simplelogin"),
        "actions": active,
        "dismissed": hidden,
        "messages": [m for m in messages if not m["ref"]],
        "counts": counts,
        "issues": [i18n.display(issue) for issue in issues],
        "teach_kinds": [
            [kind, i18n.t(REPLY_WORDS.get(kind, kind))]
            for kind in sorted(replies.MEANING, key=lambda k: k != "done")
            if kind != "unclear"
        ],
        "last_scan": data.get("last_scan"),
        "updated": time.time(),
        "language": i18n.saved(),
    }


def get():
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            return empty()
        return build(state, digest.load())


def apply(body: dict[str, Any], actor: str) -> dict[str, Any]:
    action, key = body.get("action"), body.get("key")
    if action not in ("submit", "dismiss", "handled", "restore") or not isinstance(key, str):
        raise Unavailable("action.invalid", 400)
    with core.person():
        state = storage.load()
        data = digest.load()
        collected: list[dict[str, Any]] = []
        digest.build(state, data, structured=collected)
        item = next((a for a in collected if a["key"] == key), None)
        if not item:
            raise Unavailable("action.gone", 409)
        if action == "restore":
            if not item["dismissed"] or _submitted_mail(state, key):
                raise Unavailable("action.cannot_restore", 409)
            data["dismissed"] = [k for k in data.get("dismissed", []) if k != key]
            state["digest_dismissed"] = [k for k in state.get("digest_dismissed", []) if k != key]
            actions.record(state, "restore", key, item["ref"], actor)
            digest.save(data)
            storage.save(state)
            return {"message": i18n.t("action.restored")}
        if item["dismissed"]:
            raise Unavailable("action.handled", 409)
        if action == "submit" and not item["can_submit"]:
            raise Unavailable("action.not_form", 400)
        result = actions.process_payload(
            {
                "action": "submit" if action == "submit" else "dismiss",
                "key": key,
                "ref": item["ref"],
                "fingerprint": body.get("fingerprint", ""),
                "actor": actor,
                "handled": action == "handled",
            }
        )
        return {"message": result["title"] + "."}


def refresh() -> dict[str, str]:
    """Read new replies. Never sends anything to a broker."""
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            raise Unavailable("error.not_setup", 404)
        data = digest.load()
        if demo.active():
            data["last_scan"] = clock.now()
            digest.save(data)
            return {"message": i18n.t("mailbox.demo_checked")}
        missing: list[str] = []
        try:
            found = inbound.inbox(state, missing=missing)
            inbound.set_aside(state, found)
            storage.save(state)
            digest.scan_mailbox(state, data, digest.connect(state["profile"]))
        except Exception as error:  # noqa: BLE001 - keep mailbox errors private
            storage.save(state)
            data["scan_error"] = "mailbox.check_failed"
            digest.save(data)
            notify.mailbox_failed(data["scan_error"])
            if not isinstance(error, errors.Oops):
                print(f"Mailbox check failed: {type(error).__name__}", flush=True)
            raise Unavailable(data["scan_error"], 503) from None
        data.pop("scan_error", None)
        if missing:
            data["scan_error"] = inbound.MISSING_FOLDERS + ", ".join(missing)
            digest.save(data)
            notify.mailbox_failed(data["scan_error"])
            return {"message": i18n.t("mailbox.checked")}
        digest.save(data)
        notify.after_scan(state, data)
        return {"message": i18n.t("mailbox.checked")}
