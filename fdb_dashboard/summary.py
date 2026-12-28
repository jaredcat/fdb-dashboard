"""The short digest email that points at the dashboard."""

import datetime
import html
from collections.abc import Iterable
from typing import Any, cast

from fuck_data_brokers import tracker

ORDER = (
    "Waiting on broker",
    "Needs action",
    "Deleted",
    "No record found",
    "Suppressed; deletion unconfirmed",
    "Dismissed or stopped",
    "Drafts",
)


STATES = {
    "form": ORDER[1],
    "id_wall": ORDER[1],
    "refused": ORDER[1],
    "bounced": ORDER[1],
    "form_blocked": ORDER[1],
    "done": ORDER[2],
    "no_record": ORDER[3],
    "suppressed": ORDER[4],
    "draft": ORDER[6],
}


def _group(state: dict[str, Any], request: dict[str, Any]) -> str:
    if request["state"] in ("done", "no_record", "suppressed"):
        return STATES[request["state"]]
    if request["broker"] in state.get("skip", ()):
        return ORDER[5]
    if request["state"] == "draft" and request.get("via") == "form":
        return ORDER[1]
    return STATES.get(request["state"], ORDER[0])


def _changes(state: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, int]:
    words = tracker.request_states(state)
    changes: dict[str, int] = {}
    cutoff = datetime.date.today() - datetime.timedelta(days=7)
    for ref, request in state["requests"].items():
        if previous is not None:
            changed = previous.get(ref) != request.get("state")
        else:
            changed = any(line[:10] >= cutoff.isoformat() for line in request.get("log", []))
        if changed:
            word = words.get(ref, str(request["state"]))
            changes[word] = changes.get(word, 0) + 1
    return changes


def render(
    state: dict[str, Any],
    data: dict[str, Any],
    issues: Iterable[str],
    content: dict[str, Any],
    url: str,
) -> tuple[str, str, str]:
    """(subject, text, html). Names no company."""
    needed = [a for a in content["actions"] if not a[0].startswith("issue-")]
    count = len(needed)
    if count == 1:
        intro = "1 action currently needs your attention."
    elif count:
        intro = f"{count} actions currently need your attention."
    else:
        intro = "No manual actions are currently needed."
    previous = data.get("snapshot")
    changes = _changes(state, previous)
    totals: dict[str, int] = dict.fromkeys(ORDER, 0)
    for request in state["requests"].values():
        totals[_group(state, request)] += 1

    sections = [
        (
            "Changes since the last digest"
            if previous is not None
            else "Changes in the last 7 days",
            [f"{word}: {n}" for word, n in sorted(changes.items())] or ["No changes."],
        ),
        (
            f"Overall status ({len(state['requests'])} requests)",
            [f"{name}: {n}" for i, (name, n) in enumerate(totals.items()) if n or i < 2],
        ),
    ]
    if issues:
        sections.append(("Problems to check", list(issues)))
    closing = "The dashboard always shows the current status of your requests."

    lines = [intro, "", f"Open dashboard: {url}"]
    for title, items in sections:
        lines.extend(["", title.upper(), *(f"- {item}" for item in items)])
    lines.extend(["", closing, ""])

    esc = html.escape
    blocks = "".join(
        f'<h2 style="font-size:16px">{esc(title)}</h2><ul>'
        + "".join(f"<li>{esc(item)}</li>" for item in items)
        + "</ul>"
        for title, items in sections
    )
    name = cast("dict[str, Any]", state.get("profile") or {}).get("name", "")
    page = (
        '<!doctype html><html><body style="font-family:sans-serif;color:#222">'
        "<h1>Data broker weekly digest</h1>"
        f"<p>{esc(name)} · {datetime.date.today().isoformat()}</p>"
        f"<p>{esc(intro)}</p>"
        f'<p><a href="{esc(url)}" style="background:#1f5c45;color:#fff;padding:10px 18px;'
        'border-radius:6px;text-decoration:none">Open dashboard</a></p>'
        f"{blocks}<p>{esc(closing)}</p></body></html>"
    )
    subject = (
        f"Data broker weekly digest: {count} action(s) needed"
        if count
        else "Data broker weekly digest: no action needed"
    )
    return subject, "\n".join(lines), page
