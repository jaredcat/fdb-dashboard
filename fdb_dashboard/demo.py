"""Made-up data for trying the dashboard. Never touches a mailbox."""

import datetime
import os
import time
from pathlib import Path
from typing import Any

from fuck_data_brokers import storage

from . import core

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


def active() -> bool:
    return os.environ.get("FDB_DASHBOARD_DEMO") == "1"


def email_view(profile: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    return {
        "view": True,
        "title": item.get("subject", ""),
        "details": [["From", item.get("sender", "")], ["To", profile["email"]]],
        "email_text": TEXTS.get(
            item.get("kind", ""), "Thank you. We received your message and are reviewing it."
        ),
        "extra_links": [],
        "gmail_link": "",
    }


def _day(stamp: float) -> str:
    return datetime.datetime.fromtimestamp(stamp, datetime.UTC).date().isoformat()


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
            company, status, kind = EXAMPLES[i]
            number = i + 1
            site = f"https://broker{number}.example.com"
            brokers[f"demo-{number}"] = {
                "name": company,
                "email": "" if status == "draft" else f"privacy@broker{number}.example.com",
                "website": site,
                "rights_url": site + "/privacy",
                "source": "Demo registry" if number % 2 else "Demo report",
            }
            ref = f"req-{number:08x}"
            sent = None if status == "draft" else now - (i + 2) * 86400
            log = [f"{_day(now - (i + 3) * 86400)}  Request prepared."]
            if sent:
                log.append(f"{_day(sent)}  Sent.")
            requests[ref] = {
                "ref": ref,
                "broker": f"demo-{number}",
                "law": "ccpa",
                "state": status,
                "subject": f"Request to delete personal information [{ref}]",
                "body": f"Please delete the personal information you hold about {name} and stop selling or sharing it.",
                "sent_at": sent,
                "due_at": sent + 45 * 86400 if sent else None,
                "answers": [],
                "log": log,
                "sent_ids": [],
            }
            if status == "draft":
                requests[ref]["via"] = "form"
            if kind and sent:
                messages[f"mail-{number:08x}"] = {
                    "ref": ref,
                    "unmatched": False,
                    "sender": f"privacy@broker{number}.example.com",
                    "subject": f"Your privacy request [{ref}]",
                    "message_id": f"<demo-{number}@example.com>",
                    "time": sent + 86400,
                    "kind": kind,
                    "form": site + "/privacy" if kind == "use_form" else "",
                }
        data: dict[str, Any] = {"messages": messages, "last_scan": now}
        mail: list[dict[str, str]] = []
        if slug == "john":
            data["dismissed"] = ["mail-0000000a"]
            requests["req-00000005"]["their_ref"] = "MA-48213"
            for number, company, sent in (
                (11, "Larkspur Listings", None),
                (12, "Tidewater Trace", now - 50 * 86400),
            ):
                ref, key = f"req-{number:08x}", f"demo-{number}"
                brokers[key] = {
                    "name": company,
                    "email": f"privacy@broker{number}.example.com",
                    "website": f"https://broker{number}.example.com",
                    "source": "Demo registry" if number == 12 else "Demo report",
                }
                subject = f"Request to delete personal information [{ref}]"
                log = [f"{_day((sent or now) - 86400)}  Request prepared."]
                if sent:
                    log += [f"{_day(sent)}  Sent.", f"{_day(now)}  Reminder written."]
                    mail.append(
                        {
                            "ref": ref,
                            "label": "reminder",
                            "subject": "Reminder: " + subject,
                            "body": f"I have not had a reply to my request to delete the personal information you hold about {name}.",
                        }
                    )
                requests[ref] = {
                    "ref": ref,
                    "broker": key,
                    "law": "ccpa",
                    "state": "sent" if sent else "draft",
                    "subject": subject,
                    "body": f"Please delete the personal information you hold about {name} and stop selling or sharing it.",
                    "sent_at": sent or 0,
                    "due_at": sent + 45 * 86400 if sent else 0,
                    "answers": [],
                    "log": log,
                    "sent_ids": [],
                    **({"reminded": now} if sent else {}),
                }
            for key, company, extra in (
                ("demo-13", "Meadow Profiles", {"source": "Demo registry"}),
                ("demo-14", "Quarry Finder", {"source": "Demo report", "email": ""}),
                ("demo-15", "Beacon Leads", {"source": "Demo report", "business": True}),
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
                    "rights_url": site + "/privacy",
                    **extra,
                }
        with core.person(home, shared=True):
            state = storage.load()
            state.update(profile=profile, brokers=brokers, requests=requests, mail=mail)
            storage.save(state)
            core.write_private(storage.record_file("digest.json"), data)
        people[slug] = {"home": str(home), "name": name}
    return people
