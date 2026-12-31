"""Made-up data for trying the dashboard. Never touches a mailbox."""

import datetime
import os
import time
from pathlib import Path
from typing import Any

from fuck_data_brokers import storage

from . import core, i18n, mailbody

REGISTRY, REPORT = "Demo registry", "Demo report"
PRIVACY = "/privacy"
DAY = 86400

EXAMPLES = (
    ("Northstar Records", "draft", None),
    ("Bluebird Directory", "sent", "use_form"),
    ("Cedar Data", "sent", "click_link"),
    ("Harbor Lookup", "sent", None),
    ("Maple Analytics", "acknowledged", "received"),
    ("Juniper Search", "done", "done"),
    ("Willow Insights", "no_record", "no_record"),
    ("Summit People", "suppressed", "suppressed"),
    ("Pinecone Lists", "bounced", "bounced"),
    ("Orchard Index", "sent", "unclear"),
)
TEXTS = {
    "use_form": "Thank you for contacting us. Please submit your request using our online form:\n\nhttps://broker2.example.com/privacy",
    "click_link": "Please confirm your request using this demonstration link:\n\nhttps://broker3.example.com/confirm",
    "done": "We have deleted your personal information.",
    "no_record": "We could not find any records matching your request.",
    "suppressed": "Your profile has been removed from our search results.",
}

HTML = {
    "use_form": """
<table role="presentation"><tr><td>
<h2>Bluebird Directory</h2>
<p>Thank you for contacting us. Please submit your request using our online form:</p>
<p><a href="https://broker2.example.com/privacy">Open the privacy request form</a></p>
<p>The form asks you to:</p>
<ol><li>Choose <b>Delete my information</b>.</li><li>Confirm your email address.</li></ol>
<p>Regards,<br>Bluebird Directory Support</p>
<hr>
<p><a href="https://broker2.example.com/privacy-policy">Privacy Policy</a> |
<a href="https://broker2.example.com/help">Help</a></p>
</td></tr></table>
<blockquote>On Monday, you wrote:<br>Please delete the personal information you hold about me.</blockquote>
""",
}


def active() -> bool:
    return os.environ.get("FDB_DASHBOARD_DEMO") == "1"


def email_view(profile: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    kind = item.get("kind", "")
    text = TEXTS.get(kind, "Thank you. We received your message and are reviewing it.")
    body = mailbody.build("" if kind in HTML else text, HTML.get(kind, ""))
    return {
        "view": True,
        "title": item.get("subject", ""),
        "details": [
            [i18n.t("action.from"), item.get("sender", "")],
            [i18n.t("action.to"), profile["email"]],
            [i18n.t("action.date"), _day(item.get("time", 0))],
        ],
        "date": _day(item.get("time", 0)),
        "sent_at": item.get("time", 0),
        "email_text": body.text,
        "email_body": body.blocks,
        "extra_links": body.text_links,
        "body_extra_links": body.body_links,
        "gmail_link": "",
    }


def _day(stamp: float) -> str:
    return datetime.datetime.fromtimestamp(stamp, datetime.UTC).date().isoformat()


def _request(
    ref: str, broker: str, status: str, name: str, sent: float | None, log: list[str]
) -> dict[str, Any]:
    return {
        "ref": ref,
        "broker": broker,
        "law": "ccpa",
        "state": status,
        "subject": f"Request to delete personal information [{ref}]",
        "body": f"Please delete the personal information you hold about {name} and stop selling or sharing it.",
        "sent_at": sent,
        "due_at": sent + 45 * DAY if sent else None,
        "answers": [],
        "log": log,
        "sent_ids": [],
    }


def _example(
    i: int,
    name: str,
    now: float,
    brokers: dict[str, dict[str, Any]],
    requests: dict[str, dict[str, Any]],
    messages: dict[str, dict[str, Any]],
) -> None:
    company, status, kind = EXAMPLES[i]
    number = i + 1
    key = f"demo-{number}"
    site = f"https://broker{number}.example.com"
    address = f"privacy@broker{number}.example.com"
    brokers[key] = {
        "name": company,
        "email": "" if status == "draft" else address,
        "website": site,
        "rights_url": site + PRIVACY,
        "source": REGISTRY if number % 2 else REPORT,
    }
    ref = f"req-{number:08x}"
    sent = None if status == "draft" else now - (i + 2) * DAY
    log = [f"{_day(now - (i + 3) * DAY)}  Request prepared."]
    if sent:
        log.append(f"{_day(sent)}  Sent.")
    requests[ref] = _request(ref, key, status, name, sent, log)
    if status == "draft":
        requests[ref]["via"] = "form"
    if kind and sent:
        messages[f"mail-{number:08x}"] = {
            "ref": ref,
            "unmatched": False,
            "sender": address,
            "subject": f"Your privacy request [{ref}]",
            "message_id": f"<demo-{number}@example.com>",
            "time": sent + DAY,
            "kind": kind,
            "form": site + PRIVACY if kind == "use_form" else "",
        }


def _pending(
    number: int,
    sent: float | None,
    name: str,
    now: float,
    requests: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    ref, key = f"req-{number:08x}", f"demo-{number}"
    log = [f"{_day((sent or now) - DAY)}  Request prepared."]
    request = _request(ref, key, "sent" if sent else "draft", name, sent, log)
    requests[ref] = request
    if not sent:
        request.update(sent_at=0, due_at=0)
        return []
    log += [f"{_day(sent)}  Sent.", f"{_day(now)}  Reminder written."]
    request["reminded"] = now
    return [
        {
            "ref": ref,
            "label": "reminder",
            "subject": "Reminder: " + request["subject"],
            "body": f"I have not had a reply to my request to delete the personal information you hold about {name}.",
        }
    ]


def _extras(
    name: str,
    now: float,
    data: dict[str, Any],
    brokers: dict[str, dict[str, Any]],
    requests: dict[str, dict[str, Any]],
    mail: list[dict[str, str]],
) -> None:
    data["dismissed"] = ["mail-0000000a"]
    requests["req-00000005"]["their_ref"] = "MA-48213"
    for number, company, sent in (
        (11, "Larkspur Listings", None),
        (12, "Tidewater Trace", now - 50 * DAY),
    ):
        brokers[f"demo-{number}"] = {
            "name": company,
            "email": f"privacy@broker{number}.example.com",
            "website": f"https://broker{number}.example.com",
            "source": REGISTRY if number == 12 else REPORT,
        }
        mail.extend(_pending(number, sent, name, now, requests))
    for key, company, extra in (
        ("demo-13", "Meadow Profiles", {"source": REGISTRY}),
        ("demo-14", "Quarry Finder", {"source": REPORT, "email": ""}),
        ("demo-15", "Beacon Leads", {"source": REPORT, "business": True}),
        (
            "app-demo",
            "Firefly Social",
            {
                "source": "Demo platform",
                "export_url": "https://app-demo.example.com/download",
                "delete_url": "https://app-demo.example.com/delete",
            },
        ),
    ):
        site = f"https://{key}.example.com"
        brokers[key] = {
            "name": company,
            "email": f"privacy@{key}.example.com",
            "website": site,
            "rights_url": site + PRIVACY,
            **extra,
        }


def seed(root: str) -> dict[str, dict[str, Any]]:
    """Create two people under root and return the people configuration."""
    now = time.time()
    people: dict[str, dict[str, Any]] = {}
    for slug, name, chosen in (
        ("john", "John Example", range(10)),
        ("sam", "Sam Example", range(3, 6)),
    ):
        home = Path(root) / slug
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        profile = {
            "name": name,
            "email": f"{slug}@example.com",
            "city": "Sacramento",
            "region": "California",
            "country": "US",
            "place": "california",
        }
        brokers: dict[str, dict[str, Any]] = {}
        requests: dict[str, dict[str, Any]] = {}
        messages: dict[str, dict[str, Any]] = {}
        for i in chosen:
            _example(i, name, now, brokers, requests, messages)
        data: dict[str, Any] = {"messages": messages, "last_scan": now}
        mail: list[dict[str, str]] = []
        if slug == "john":
            _extras(name, now, data, brokers, requests, mail)
        with core.person(home, shared=True):
            state = storage.load()
            state.update(profile=profile, brokers=brokers, requests=requests, mail=mail)
            storage.save(state)
            core.write_private(storage.record_file("digest.json"), data)
        people[slug] = {"home": str(home), "name": name}
    return people
