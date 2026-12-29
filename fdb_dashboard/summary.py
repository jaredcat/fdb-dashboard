"""The short digest email that points at the dashboard."""

import datetime
import html
from collections.abc import Iterable
from typing import Any, cast

from fuck_data_brokers import tracker

from . import i18n

ORDER = (
    "digest.waiting",
    "digest.needs_action",
    "digest.deleted",
    "digest.no_record",
    "digest.suppressed",
    "digest.stopped",
    "digest.drafts_group",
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
        return i18n.t(STATES[request["state"]])
    if request["broker"] in state.get("skip", ()):
        return i18n.t(ORDER[5])
    if request["state"] == "draft" and request.get("via") == "form":
        return i18n.t(ORDER[1])
    return i18n.t(STATES.get(request["state"], ORDER[0]))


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
        intro = i18n.t("digest.one_action")
    elif count:
        intro = i18n.t("digest.many_actions", count=count)
    else:
        intro = i18n.t("digest.none_needed")
    previous = data.get("snapshot")
    changes = _changes(state, previous)
    totals: dict[str, int] = dict.fromkeys((i18n.t(key) for key in ORDER), 0)
    for request in state["requests"].values():
        totals[_group(state, request)] += 1

    shown_issues = [i18n.display(issue) for issue in issues]
    sections = [
        (
            i18n.t(
                "digest.changes_since_title"
                if previous is not None
                else "digest.changes_week_title"
            ),
            [f"{word}: {n}" for word, n in sorted(changes.items())]
            or [i18n.t("digest.no_changes_short")],
        ),
        (
            i18n.t("digest.overall_html", count=len(state["requests"])),
            [f"{name}: {n}" for i, (name, n) in enumerate(totals.items()) if n or i < 2],
        ),
    ]
    if shown_issues:
        sections.append((i18n.t("digest.problems"), shown_issues))
    closing = i18n.t("digest.always")

    lines = [intro, "", i18n.t("digest.open_dashboard", url=url)]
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
        f'<!doctype html><html lang="{esc(i18n.current())}"><body style="font-family:sans-serif;color:#222">'
        f"<h1>{esc(i18n.t('digest.heading'))}</h1>"
        f"<p>{esc(name)} · {esc(i18n.format_long_date())}</p>"
        f"<p>{esc(intro)}</p>"
        f'<p><a href="{esc(url)}" style="background:#1f5c45;color:#fff;padding:10px 18px;'
        f'border-radius:6px;text-decoration:none">{esc(i18n.t("digest.open_dashboard_html"))}</a></p>'
        f"{blocks}<p>{esc(closing)}</p></body></html>"
    )
    subject = (
        i18n.t("digest.subject_needed", count=count) if count else i18n.t("digest.subject_none")
    )
    return subject, "\n".join(lines), page
