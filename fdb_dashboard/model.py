"""What the dashboard shows, read from upstream state."""

import datetime
import time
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

from . import actions, brokers, core, demo, digest, outbox, results
from .core import Unavailable

REPLY_WORDS = {
    "received": "Broker acknowledged the request",
    "done": "Broker says the data was deleted",
    "no_record": "Broker says it holds no record",
    "suppressed": "Broker says opted out; deletion unconfirmed",
    "delayed": "Delivery delayed",
    "use_form": "Broker requested a form",
    "click_link": "Broker requested confirmation",
    "wants_id": "Broker requested identification",
    "wants_details": "Broker requested more information",
    "refused": "Broker refused the request",
    "moved": "Broker suggested another contact",
    "bounced": "Email bounced",
}
STATUS_WORDS = {
    "done": "Deleted",
    "no_record": "No record found",
    "suppressed": "Suppressed; deletion unconfirmed",
    "sent": "Sent, waiting for broker",
    "acknowledged": "Received by broker",
    "form": "Form required",
    "draft": "Draft",
}
HISTORY_WORDS = {
    "submit": "You recorded the form as submitted.",
    "handled": "You marked the reply as handled.",
    "dismiss": "You dismissed a reminder.",
    "restore": "You restored a reminder.",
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
            "summary": REPLY_WORDS.get(item.get("kind"), "Reply received"),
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
                "text": HISTORY_WORDS.get(event.get("action"), "Updated."),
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


def _commands(
    state: dict[str, Any],
    request: dict[str, Any],
    broker: dict[str, Any],
    queued: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    can_submit: bool,
) -> dict[str, Any]:
    """The request actions that apply now, mirroring upstream's own checks."""
    ref, key, status = request["ref"], request["broker"], request.get("state", "")
    skipped = key in state.get("skip", ())
    sent = bool(request.get("sent_at"))
    form = records.form_waiting(request)
    via_form = request.get("via") == "form"
    usable = bool(broker) and not broker.get("left_out") and regions.allowed(state, request)
    usable = usable and (sent or not (roster.apps_avoided(state) and roster.is_app(key)))
    result: dict[str, Any] = {"sent": "", "submit": False, "noid": False, "formproblem": []}
    if not usable:
        return result
    if form:
        result["submit"] = not can_submit and not skipped
    elif len(queued) == 1:
        result["sent"] = queued[0]["id"]
    result["noid"] = not skipped and (form or (via_form and status in OPEN))
    if skipped:
        return result
    if status == "form_blocked":
        result["formproblem"] = ["retry"]
        return result
    involved = (
        form
        or via_form
        or bool(request.get("form_url"))
        or any(m["kind"] in FORM_REPLIES for m in messages)
    )
    blocked = any(m["ref"] == ref and m["label"] != "reminder" for m in state.get("mail", []))
    if involved and not blocked and (form or (sent and status in OPEN)):
        result["formproblem"] = [
            reason
            for reason in ("broken", "details")
            if "form_" + reason not in request.get("answers", [])
        ]
    return result


def build(state: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    profile = person.need_profile(state)
    messages = _messages(data)
    collected: list[dict[str, Any]] = []
    digest.build(state, data, structured=collected)
    active = [a for a in collected if not a["dismissed"]]
    hidden = [a for a in collected if a["dismissed"] and not _submitted_mail(state, a["key"])]
    with_action = {a["ref"]: a for a in active if a["ref"]}
    dismissed_refs = {a["ref"] for a in hidden if a["ref"]}
    words = tracker.request_states(state)
    skipped = set(state.get("skip", ()))
    queued = outbox.listing(state)
    submittable = {a["ref"] for a in active if a["can_submit"]}

    requests: list[dict[str, Any]] = []
    for ref, request in state["requests"].items():
        broker = state.get("brokers", {}).get(request["broker"], {})
        status = request.get("state", "")
        label: str = STATUS_WORDS.get(status) or words.get(ref, str(status))
        if status == "draft":
            label = "Form not submitted" if request.get("via") == "form" else "Email draft"
        related = [
            m
            for m in messages
            if m["ref"] == ref
            and m["kind"] in CLOSED
            and m["time"] >= (request.get("sent_at") or 0)
        ]
        if related and status not in ("done", "no_record"):
            status = related[0]["kind"]
            label = STATUS_WORDS[status]
        if ref in with_action:
            category = "action"
        elif status in CLOSED:
            category = "completed"
        elif (
            ref in dismissed_refs
            or request["broker"] in skipped
            or broker.get("left_out")
            or not regions.allowed(state, request)
        ):
            category = "dismissed"
        elif status == "draft":
            category = "draft"
        else:
            category = "waiting"
        form = digest.safe_url(formcheck.request_form(state, request))
        note, withheld = formcheck.saved_check(state, request)
        if ref in with_action and with_action[ref]["form"]:
            form = with_action[ref]["form"]
        own = [m for m in messages if m["ref"] == ref]
        mine = [item for item in queued if item["ref"] == ref]
        filling = (
            category not in ("dismissed", "completed")
            and (ref in submittable or records.form_waiting(request))
            and regions.allowed(state, request)
        )
        requests.append(
            {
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
                "skipped": request["broker"] in skipped,
                "queued": len(mine),
                "commands": _commands(state, request, broker, mine, own, ref in submittable),
            }
        )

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
        "issues": issues,
        "teach_kinds": [
            [kind, REPLY_WORDS.get(kind, kind)]
            for kind in sorted(replies.MEANING, key=lambda k: k != "done")
            if kind != "unclear"
        ],
        "last_scan": data.get("last_scan"),
        "updated": time.time(),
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
        raise Unavailable("Invalid action.", 400)
    with core.person():
        state = storage.load()
        data = digest.load()
        collected: list[dict[str, Any]] = []
        digest.build(state, data, structured=collected)
        item = next((a for a in collected if a["key"] == key), None)
        if not item:
            raise Unavailable(
                "This item is no longer waiting for action. Refresh the dashboard.", 409
            )
        if action == "restore":
            if not item["dismissed"] or _submitted_mail(state, key):
                raise Unavailable("This reminder cannot be restored.", 409)
            data["dismissed"] = [k for k in data.get("dismissed", []) if k != key]
            state["digest_dismissed"] = [k for k in state.get("digest_dismissed", []) if k != key]
            actions.record(state, "restore", key, item["ref"], actor)
            digest.save(data)
            storage.save(state)
            return {"message": "Reminder restored."}
        if item["dismissed"]:
            raise Unavailable("This item has already been handled.", 409)
        if action == "submit" and not item["can_submit"]:
            raise Unavailable("This item is not waiting for a form.", 400)
        result = actions.process_payload(
            {
                "action": "submit" if action == "submit" else "dismiss",
                "key": key,
                "ref": item["ref"],
                "fingerprint": body.get("fingerprint", ""),
                "actor": actor,
                "handled": action == "handled",
            },
            True,
        )
        return {"message": result["title"] + "."}


def refresh() -> dict[str, str]:
    """Read new replies. Never sends anything to a broker."""
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            raise Unavailable("This profile has not been set up.", 404)
        data = digest.load()
        if demo.active():
            data["last_scan"] = clock.now()
            digest.save(data)
            return {"message": "Demo mailbox checked. No new replies."}
        missing: list[str] = []
        try:
            found = inbound.inbox(state, missing=missing)
            inbound.set_aside(state, found)
            storage.save(state)
            digest.scan_mailbox(state, data, digest.connect(state["profile"]))
        except Exception as error:  # noqa: BLE001 - keep mailbox errors private
            storage.save(state)
            data["scan_error"] = (
                "Could not check the mailbox for new replies. Check the mailbox connection."
            )
            digest.save(data)
            if not isinstance(error, errors.Oops):
                print(f"Mailbox check failed: {type(error).__name__}", flush=True)
            raise Unavailable(data["scan_error"], 503) from None
        data.pop("scan_error", None)
        if missing:
            data["scan_error"] = inbound.MISSING_FOLDERS + ", ".join(missing)
        digest.save(data)
        return {"message": "Mailbox checked for new replies."}
