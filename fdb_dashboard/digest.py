"""Weekly digest of data broker requests and the actions that need a person."""

import datetime
import email
import email.policy
import hashlib
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
from collections.abc import Sequence
from email.message import EmailMessage
from typing import Any

from fuck_data_brokers import (
    addresses,
    cloudmail,
    formcheck,
    inbound,
    laws,
    mailsettings,
    person,
    records,
    regions,
    replies,
    storage,
    tracker,
)

from . import config, core, mailbox, summary

CLI = config.cli_name()
CLOSED = {"done", "no_record"}


def clean(value: object) -> str:
    return " ".join(str(value or "").split())


def load() -> dict[str, Any]:
    path = storage.record_file("digest.json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save(data: dict[str, Any]) -> None:
    core.write_private(storage.record_file("digest.json"), data)


def recipient(profile: dict[str, Any], data: dict[str, Any]) -> str:
    if data.get("recipient"):
        return data["recipient"]
    known = person.lookup_emails(profile)
    return known[0] if known else profile["email"]


def short_id(prefix: str, value: str) -> str:
    return prefix + "-" + hashlib.sha256(value.encode()).hexdigest()[:8]


def safe_url(value: object) -> str:
    value = str(value or "").strip().rstrip(";,")
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme in ("https", "http") and parsed.netloc:
        return value
    return ""


def mail_link(profile: dict[str, Any], message_id: str | None, subject: str) -> str:
    query = "rfc822msgid:" + message_id.strip("<>") if message_id else subject
    target = (
        "https://mail.google.com/mail/?"
        + urllib.parse.urlencode({"authuser": profile["email"]})
        + "#search/"
        + urllib.parse.quote(query, safe="")
    )
    # Gmail can ignore authuser and open the default account.
    return "https://accounts.google.com/AccountChooser?" + urllib.parse.urlencode(
        {"continue": target, "Email": profile["email"], "service": "mail"},
        quote_via=urllib.parse.quote,
    )


def match_request(state: dict[str, Any], sender: str, subject: str, body: str, quoted: Any) -> str:
    sent = {
        ref: r
        for ref, r in state["requests"].items()
        if r.get("sent_at") and r["broker"] in state.get("brokers", {})
    }
    for text in (subject, body):
        for ref in re.findall(r"req-[0-9a-f]{8}", text.lower()):
            if ref in sent:
                return ref
    for ref, request in sent.items():
        if inbound.answers_letter(request, quoted):
            return ref

    domain = addresses.plain_domain(sender)
    matches: list[str] = []
    for ref, request in sent.items():
        broker = state["brokers"][request["broker"]]
        own = inbound.own_domains(broker)
        if (domain and any(inbound.under(domain, d) for d in own)) or (
            inbound.platform(sender) and any(domain.split(".")[0] == d.split(".")[0] for d in own)
        ):
            matches.append(ref)
    if len(matches) == 1:
        return matches[0]

    # Some support platforms send from a different domain and omit the reference.
    matches = []
    combined = (subject + "\n" + body).lower()
    for ref, request in sent.items():
        broker = state["brokers"][request["broker"]]
        own = inbound.own_domains(broker)
        name = inbound.core_name(broker.get("name"))
        if any(
            re.search(r"(?<![\w.-])(?:www\.)?" + re.escape(d) + r"(?![\w.-])", combined)
            for d in own
        ) or (len(name) >= 5 and name in inbound.core_name(combined)):
            matches.append(ref)
    return matches[0] if len(matches) == 1 else ""


def scan_mailbox(state: dict[str, Any], data: dict[str, Any], box: Any) -> None:
    profile = state["profile"]
    mine = {a.lower() for a in person.own_emails(profile)}
    sent = [r["sent_at"] for r in state["requests"].values() if r.get("sent_at")]
    if not sent:
        return
    cache = data.setdefault("messages", {})
    started = time.time()
    since = min(sent) - 86400
    if data.get("last_scan"):
        since = max(since, data["last_scan"] - 86400)
    for sender_header, subject, mid, stamp, _, download in box.messages(since):
        sender = addresses.sender(sender_header)
        if sender in mine:
            continue
        key = short_id("mail", mid or f"{sender_header}\0{subject}\0{stamp}")
        # Retry matching if the message arrived before its request was recorded.
        if key in cache and (cache[key].get("ref") or not cache[key].get("unmatched")):
            continue
        raw = download()
        form = ""
        try:
            message = email.message_from_bytes(raw, policy=email.policy.default)
            text = inbound.message_text(message)
            ref = match_request(state, sender, subject or "", text, inbound.quoted_ids(message))
            domain = addresses.plain_domain(sender)
            if not ref and inbound.under(domain, "google.com"):
                cache[key] = {"ignore": True}
                continue
            request = state["requests"].get(ref)
            broker: dict[str, Any] = {}
            if request:
                broker = state["brokers"][request["broker"]]
                text = replies.without_our_words(text, replies.our_letters(state, request))
                company = broker.get("name", request["broker"])
            else:
                company = ""
            kind = replies.classify(
                text,
                state.get("learned", ()),
                inbound.automatic_reply(message),
                letter=request.get("body", "") if request else "",
                company=company,
            )
            if request and kind == "use_form":
                form = formcheck.form_link(text, broker, profile, ref)
        except (ValueError, LookupError, TypeError, AttributeError):
            ref = ""
            kind = "unclear"
        if sender.split("@")[0] in inbound.DAEMONS:
            kind = "bounced"
        cache[key] = {
            "ref": ref,
            "unmatched": not bool(ref),
            "sender": sender,
            "subject": clean(subject),
            "message_id": mid or "",
            "time": stamp,
            "kind": kind,
            "form": form,
        }
    data["last_scan"] = started


def complaints(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Find requests that need a decision without creating reminder drafts."""
    result: list[dict[str, Any]] = []
    queued = {item["ref"] for item in state.get("mail", [])}
    now = time.time()
    for request in state["requests"].values():
        if request["ref"] in queued:
            continue
        regulator, how = laws.REGULATOR[request["law"]]
        why = ""
        if (
            "final_notice" in request.get("answers", [])
            and request.get("notice_due", 0) < now
            and request["state"] not in ("done", "no_record", "suppressed")
        ):
            why = "refused twice and ignored the final notice"
        elif (
            tracker.waiting_for_reply(request)
            and request.get("reminded")
            and request["reminded"] + tracker.SILENCE_DAYS * 86400 < now
        ):
            why = (
                "never answered" if request["state"] == "sent" else "did not carry it out"
            ) + ", even after a reminder"
        if why:
            result.append(
                {
                    "ref": request["ref"],
                    "why": why,
                    "regulator": regulator,
                    "how": how,
                }
            )
    return result


def snapshot(state: dict[str, Any]) -> dict[str, str]:
    return {ref: r.get("state", "") for ref, r in state["requests"].items()}


def build(
    state: dict[str, Any],
    data: dict[str, Any],
    issues: Sequence[str] = (),
    active_keys: set[str] | None = None,
    content: dict[str, Any] | None = None,
    structured: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    profile = person.need_profile(state)
    requests = state["requests"]
    brokers = state.get("brokers", {})
    skipped = set(state.get("skip", ()))
    dismissed = set(data.get("dismissed", [])) | set(state.get("digest_dismissed", []))
    from . import actions as confirmations

    links = confirmations.enabled()

    def submit_link(key: str, ref: str, command: str | None = None) -> str:
        if links:
            return "I submitted the form: " + confirmations.link(state, "submit", key, ref)
        return f"After submitting: {CLI} {command}" if command else ""

    def dismiss_link(key: str, ref: str, label: str, command: str) -> str:
        if links:
            return f"{label}: " + confirmations.link(state, "dismiss", key, ref)
        return f"{command}: {CLI} digest-done {key}"

    actions: list[tuple[str, str, list[str]]] = []
    now = time.time()

    def name(request: dict[str, Any]) -> str:
        return clean(brokers.get(request["broker"], {}).get("name") or request["broker"])

    def active(request: dict[str, Any]) -> bool:
        return (
            request["broker"] not in skipped
            and not brokers.get(request["broker"], {}).get("left_out")
            and regions.allowed(state, request)
        )

    def label(request: dict[str, Any]) -> str:
        return f"{name(request)} [{request['ref']}]"

    seen: set[str] = set()

    def add(
        key: str,
        title: str,
        details: list[str],
        ref: str = "",
        kind: str = "",
        form: str = "",
        can_submit: bool = False,
    ) -> None:
        if key in seen:
            return
        seen.add(key)
        hidden = key in dismissed
        shown = [d for d in details if d]
        if structured is not None:
            words = [
                d
                for d in shown
                if ("://" not in d or (kind == "complaint" and d in details[:2]))
                and not d.startswith(("From:", "Subject:"))
                and CLI not in d
            ]
            structured.append(
                {
                    "key": key,
                    "ref": ref or "",
                    "title": title,
                    "kind": kind,
                    "description": " ".join(words),
                    "form": form,
                    "can_submit": can_submit,
                    "dismissed": hidden,
                    "fingerprint": confirmations.fingerprint(requests.get(ref)),
                }
            )
        if not hidden:
            actions.append((key, title, shown))
            if active_keys is not None:
                active_keys.add(key)

    for issue in issues:
        add(short_id("issue", issue), "Check the weekly run", [issue], kind="issue")

    forms = records.forms_waiting(state)
    form_refs = {r["ref"] for r in forms}
    for request in forms:
        ref = request["ref"]
        url = safe_url(formcheck.request_form(state, request))
        bounced = bool(request.get("bounced_to"))
        form_key = "form-" + ref + ("-reminder" if request.get("reminded") else "")
        add(
            form_key,
            label(request) + ": submit a form",
            [
                "The email bounced. Find another way to submit the request."
                if bounced
                else "This broker requires its own form.",
                url or "No form address is recorded. Check the broker's privacy page.",
                submit_link(form_key, ref, f"sent {ref}"),
                dismiss_link(form_key, ref, "Dismiss this reminder", "To dismiss this reminder"),
            ],
            ref,
            "form",
            url,
            True,
        )

    messages = sorted(
        ((key, item) for key, item in data.get("messages", {}).items() if not item.get("ignore")),
        key=lambda pair: pair[1].get("time", 0),
    )
    for index, (key, item) in enumerate(messages):
        ref = item.get("ref")
        request = requests.get(ref)
        kind = item.get("kind")
        if ref and not request:
            continue
        if request:
            if not active(request) or request["state"] in CLOSED:
                continue
            later = [other for _, other in messages[index + 1 :] if other.get("ref") == ref]
            if any(other.get("kind") in CLOSED for other in later):
                continue
            if kind == "use_form":
                if ref in form_refs:
                    continue
                arrived = (
                    datetime.datetime.fromtimestamp(item.get("time", 0), datetime.UTC)
                    .date()
                    .isoformat()
                )
                if any(
                    "form submitted" in line.lower() and line[:10] > arrived
                    for line in request.get("log", [])
                ):
                    continue
            if kind == "bounced":
                continue  # The request's current state covers bounces.
            if kind in ("wants_id", "wants_details", "refused") and request["state"] in (
                "answered",
                "refused",
            ):
                continue  # The tool drafted a response or the request is refused.

        if kind in ("received", "done", "no_record", "suppressed", "delayed"):
            continue
        if kind == "click_link":
            action = (
                "Confirm this request if the link in the original email belongs to the broker. "
                "Confirmation links can expire quickly."
            )
        elif kind == "use_form":
            action = "The broker asks you to use its online form."
        elif kind in ("wants_id", "wants_details"):
            action = "The broker asks for additional personal information. Review the request before sharing anything."
        elif kind == "refused":
            action = "The broker refused the request. Review its response."
        elif kind == "moved":
            action = (
                "The broker suggested another contact address. Verify it on the broker's website."
            )
        else:
            action = "Review this email; the tool could not determine whether it needs action."

        details = [
            action,
            f"From: {item['sender']}",
            f"Subject: {item['subject']}",
        ]
        if request and kind == "use_form":
            details.append(
                safe_url(item.get("form")) or safe_url(formcheck.request_form(state, request))
            )
        if links:
            details.append(
                "View original email: " + confirmations.link(state, "view", key, ref or "")
            )
        else:
            details.append(mail_link(profile, item.get("message_id"), item.get("subject", "")))
        if links and request and kind == "use_form":
            details.append(submit_link(key, ref))
        details.append(
            dismiss_link(
                key,
                ref,
                "Mark as handled" if kind == "click_link" else "Dismiss this reminder",
                "When handled",
            )
        )
        title = label(request) if request else "Unmatched email"
        form = ""
        if request and kind in ("use_form", "bounced", "refused", "moved", "wants_id"):
            form = safe_url(item.get("form")) or safe_url(formcheck.request_form(state, request))
        add(
            key,
            title + ": review reply",
            details,
            ref if request else "",
            kind or "unclear",
            form,
            bool(request) and (kind == "use_form" or records.form_waiting(request)),
        )

    for request in requests.values():
        ref = request["ref"]
        if not active(request):
            continue
        if request["state"] in ("bounced", "form_blocked", "id_wall", "refused"):
            descriptions = {
                "bounced": "The email bounced. Find another contact address or form on the broker's website.",
                "form_blocked": "This request is on hold because of a form problem. Check the broker's privacy page.",
                "id_wall": "The broker requires an identity document. Decide whether to file a complaint or stop this request.",
                "refused": "The broker refused again. Decide whether to file a complaint or stop this request.",
            }
            add(
                f"{request['state']}-{ref}",
                label(request) + ": needs attention",
                [
                    descriptions[request["state"]],
                    safe_url(addresses.form_url(brokers[request["broker"]])),
                    dismiss_link(
                        f"{request['state']}-{ref}",
                        ref,
                        "Dismiss this reminder",
                        "To dismiss this reminder",
                    ),
                ],
                ref,
                request["state"],
                safe_url(addresses.form_url(brokers[request["broker"]])),
            )

    for complaint in complaints(state):
        ref = complaint["ref"]
        request = requests[ref]
        if not active(request) or any(k.endswith("-" + ref) for k in seen - dismissed):
            continue
        key = "complaint-" + ref
        add(
            key,
            label(request) + ": no resolution",
            [
                f"The broker {complaint['why']}.",
                f"You can complain to {complaint['regulator']}. {clean(complaint['how'])}"
                if complaint["regulator"]
                else clean(complaint["how"]),
                dismiss_link(key, ref, "Dismiss this reminder", "To dismiss this reminder"),
            ],
            ref,
            "complaint",
        )

    automatic = os.environ.get("FDB_SCHEDULED_SEND", "false").lower() == "true"
    pending = [item for item in records.unsent(state) if active(requests[item["ref"]])]
    held = tracker.held(state)
    failed = [item for item in pending if requests[item["ref"]].get("send_refused")]
    manual = [
        item
        for item in pending
        if not automatic
        or item["ref"] in held
        or (
            item["label"] == "request"
            and (
                requests[item["ref"]].get("regional_batch") or tracker.needs_letters_warning(state)
            )
        )
    ]
    if manual:
        add(
            "pending-mail",
            f"{len(manual)} email(s) waiting for you to send",
            [
                f"Review: {CLI} pages",
                f"Send: {CLI} send --limit 20",
            ],
            kind="pending",
        )
    if failed:
        add(
            "failed-mail",
            f"{len(failed)} email(s) were refused by the mail server",
            [
                ", ".join(label(requests[item["ref"]]) for item in failed),
                f"Review and retry: {CLI} send",
            ],
            kind="failed",
        )

    words = tracker.request_states(state)
    counts: dict[str, int] = {}
    for value in words.values():
        counts[value] = counts.get(value, 0) + 1

    lines: list[str] = []
    if actions:
        lines.append(f"ACTION NEEDED ({len(actions)})")
        for number, (_, title, details) in enumerate(actions, 1):
            lines.extend(["", f"{number}. {title}"])
            lines.extend("   " + detail for detail in details)
    else:
        lines.append("No manual actions needed this week.")

    previous = data.get("snapshot")
    lines.extend(
        [
            "",
            "CHANGES SINCE THE LAST DIGEST"
            if previous is not None
            else "CHANGES IN THE LAST 7 DAYS",
        ]
    )
    changes: list[str] = []
    drafts = 0
    cutoff = datetime.datetime.fromtimestamp(now - 7 * 86400, datetime.UTC).date().isoformat()
    for ref, request in requests.items():
        if previous is not None:
            changed = previous.get(ref) != request.get("state")
        else:
            changed = any(line[:10] >= cutoff for line in request.get("log", []))
        if not changed:
            continue
        if request.get("state") == "draft" and request.get("via") != "form":
            drafts += 1
        else:
            changes.append(f"- {label(request)}: {words.get(ref, request['state'])}")
    if drafts:
        changes.append(f"- Draft emails: {drafts}")
    lines.extend(changes or ["- No changes."])

    lines.extend(["", f"OVERALL STATUS ({len(requests)} requests)"])
    for value, count in sorted(counts.items()):
        lines.append(f"- {value}: {count}")
    if automatic and pending:
        lines.append(
            f"- {len(pending)} email(s) remain queued; automatic sending is enabled for the weekly run."
        )
    lines.append("")
    body = "\n".join(lines)
    if links:
        lines.append("Action links open a confirmation page and expire after 30 days.")
    if CLI in body:
        lines.append("Run commands in the dashboard environment.")
    lines.append(f"Dedicated mailbox: {profile['email']}")
    if content is not None:
        content.update(
            actions=actions,
            changes=changes or ["- No changes."],
            changes_title=(
                "Changes since the last digest"
                if previous is not None
                else "Changes in the last 7 days"
            ),
            total=len(requests),
            counts=counts,
            notes=[
                f"{len(pending)} email(s) remain queued; automatic sending is enabled for the weekly run."
            ]
            if automatic and pending
            else [],
            footer=body_footer(lines),
        )
    subject = (
        f"Data broker weekly digest: {len(actions)} action(s) needed"
        if actions
        else "Data broker weekly digest: no action needed"
    )
    return subject, "\n".join(lines) + "\n"


def body_footer(lines: list[str]) -> list[str]:
    last_blank = max(index for index, line in enumerate(lines) if not line)
    return lines[last_blank + 1 :]


def html_body(body: str, content: dict[str, Any] | None = None) -> str:
    """Render the digest as a lightly styled email with inline styles."""
    if content is None:
        raise ValueError("Structured digest content is required.")

    esc = html.escape
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif"

    def anchor(url: str, text: str, style: str = "") -> str:
        return (
            f'<a href="{esc(url, quote=True)}" '
            f'style="color:#1d4ed8;text-decoration:underline;{style}">{esc(text)}</a>'
        )

    def linked(text: str) -> str:
        parts = re.split(r"(https?://\S+)", text)
        return "".join(
            anchor(part, part) if index % 2 else esc(part) for index, part in enumerate(parts)
        )

    def section(title: str) -> str:
        return (
            '<h2 style="margin:28px 0 12px;font-size:17px;line-height:1.3;'
            f'font-weight:600;color:#111827;">{esc(title)}</h2>'
        )

    output: list[str] = [
        (
            '<h1 style="margin:0 0 6px;font-size:23px;line-height:1.3;'
            'font-weight:600;color:#111827;">Data broker weekly digest</h1>'
        ),
        '<p style="margin:0;font-size:14px;color:#6b7280;">'
        + esc(datetime.datetime.now().strftime("%B %-d, %Y"))
        + "</p>",
    ]

    actions: list[tuple[str, str, list[str]]] = content["actions"]
    if actions:
        output.append(section(f"Action needed ({len(actions)})"))
    else:
        output.append(
            '<p style="margin:24px 0 0;padding:14px 16px;background:#f0fdf4;'
            'border:1px solid #dcfce7;border-radius:8px;color:#166534;">'
            "No manual actions needed this week.</p>"
        )

    for _, title, details in actions:
        match = re.fullmatch(r"(.+) \[(req-[0-9a-f]{8})\]: (.+)", title)
        if match:
            company, ref, task = match.groups()
            heading = (
                '<h3 style="margin:0 0 3px;font-size:16px;line-height:1.4;'
                f'font-weight:600;color:#111827;">{esc(company)}</h3>'
                '<div style="margin:0 0 12px;font-size:13px;color:#6b7280;">'
                f"{esc(task[:1].upper() + task[1:])} &nbsp;·&nbsp; {esc(ref)}</div>"
            )
        else:
            heading = (
                '<h3 style="margin:0 0 12px;font-size:16px;line-height:1.4;'
                f'font-weight:600;color:#111827;">{esc(title)}</h3>'
            )
        card = [heading]
        buttons: list[str] = []
        for detail in details:
            action = re.fullmatch(
                r"(I submitted the form|Dismiss this reminder|Mark as handled): (https?://\S+)",
                detail,
            )
            if action:
                primary = action[1] != "Dismiss this reminder"
                style = (
                    "display:inline-block;margin:0 6px 6px 0;padding:8px 12px;"
                    "border-radius:6px;font-size:13px;line-height:1.3;"
                    "font-weight:600;text-decoration:none;"
                )
                if primary:
                    style += "background:#1d4ed8;border:1px solid #1d4ed8;color:#ffffff;"
                else:
                    style += "background:#ffffff;border:1px solid #d1d5db;color:#374151;"
                buttons.append(
                    f'<a href="{esc(action[2], quote=True)}" style="{style}">{esc(action[1])}</a>'
                )
                continue

            if detail.startswith("View original email: "):
                url = detail.removeprefix("View original email: ")
                card.append(
                    '<div style="margin:0 0 8px;">' + anchor(url, "View original email") + "</div>"
                )
                continue

            if re.fullmatch(r"https?://\S+", detail):
                parsed = urllib.parse.urlsplit(detail)
                if parsed.netloc in ("mail.google.com", "accounts.google.com"):
                    rendered = anchor(detail, "View original email in Gmail")
                else:
                    rendered = (
                        anchor(detail, "Open broker website")
                        + '<span style="color:#6b7280;font-size:13px;"> &nbsp;'
                        + esc(parsed.netloc)
                        + "</span>"
                    )
                card.append(f'<div style="margin:0 0 8px;">{rendered}</div>')
            elif detail.startswith(("From: ", "Subject: ")):
                key, value = detail.split(": ", 1)
                card.append(
                    '<div style="margin:0 0 4px;font-size:13px;color:#6b7280;">'
                    f'<span style="font-weight:600;">{esc(key)}:</span> {esc(value)}</div>'
                )
            elif CLI in detail:
                card.append(
                    '<div style="margin:8px 0 0;font-size:13px;color:#374151;">'
                    + linked(detail)
                    + "</div>"
                )
            else:
                card.append(f'<div style="margin:0 0 10px;color:#374151;">{linked(detail)}</div>')
        if buttons:
            card.append(
                '<div style="margin-top:14px;padding-top:12px;'
                'border-top:1px solid #f0f0f0;">' + "".join(buttons) + "</div>"
            )
        output.append(
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="width:100%;border-collapse:separate;margin:0 0 12px;">'
            '<tr><td style="padding:16px;background:#ffffff;border:1px solid #e5e7eb;'
            "border-radius:8px;font-size:14px;line-height:1.5;overflow-wrap:anywhere;"
            'word-break:break-word;">' + "".join(card) + "</td></tr></table>"
        )

    def table(rows: list[tuple[str, str]]) -> str:
        rendered: list[str] = []
        for left, right in rows:
            rendered.append(
                '<tr><td style="padding:9px 12px 9px 0;border-bottom:1px solid #eeeeee;'
                f'vertical-align:top;color:#374151;">{left}</td>'
                '<td align="right" style="padding:9px 0;border-bottom:1px solid #eeeeee;'
                f'vertical-align:top;color:#374151;">{right}</td></tr>'
            )
        return (
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="width:100%;border-collapse:collapse;font-size:14px;line-height:1.5;">'
            + "".join(rendered)
            + "</table>"
        )

    output.append(section(content["changes_title"]))
    change_rows: list[tuple[str, str]] = []
    for change in content["changes"]:
        match = re.fullmatch(r"- (.+) \[(req-[0-9a-f]{8})\]: (.+)", change)
        if match:
            company, ref, status = match.groups()
            change_rows.append(
                (
                    (
                        f'<span style="font-weight:600;color:#111827;">{esc(company)}</span>'
                        f'<br><span style="font-size:12px;color:#6b7280;">{esc(ref)}</span>'
                    ),
                    esc(status[:1].upper() + status[1:]),
                )
            )
        else:
            change_rows.append((esc(change.removeprefix("- ")), ""))
    output.append(table(change_rows))

    output.append(section(f"Overall status ({content['total']} requests)"))
    status_rows = [
        (esc(value[:1].upper() + value[1:]), f"<strong>{count}</strong>")
        for value, count in sorted(content["counts"].items())
    ]
    if status_rows:
        output.append(table(status_rows))
    for note in content["notes"]:
        output.append(f'<p style="margin:10px 0 0;font-size:13px;color:#6b7280;">{esc(note)}</p>')

    footer = "<br>".join(esc(line) for line in content["footer"])
    output.append(
        '<div style="margin-top:28px;padding-top:16px;border-top:1px solid #e5e7eb;'
        f'font-size:12px;line-height:1.6;color:#6b7280;">{footer}</div>'
    )
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light"></head>'
        f'<body style="margin:0;padding:0;background:#f6f7f9;font-family:{font};">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="width:100%;background:#f6f7f9;"><tr><td align="center" style="padding:16px 8px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="width:100%;max-width:640px;background:#ffffff;border-radius:10px;">'
        f'<tr><td style="padding:24px 20px;font-family:{font};font-size:14px;'
        'line-height:1.5;color:#374151;overflow-wrap:anywhere;word-break:break-word;">'
        + "".join(output)
        + "</td></tr></table></td></tr></table></body></html>"
    )


def connect(profile: dict[str, Any]) -> Any:
    settings = mailsettings.load(profile)
    if mailbox.cloud(settings):
        return cloudmail.connect(settings)
    return mailbox.Imap(profile)


def render(
    state: dict[str, Any], data: dict[str, Any], issues: Sequence[str] = ()
) -> tuple[str, str, str]:
    """(subject, plain text, html) of the digest."""
    url = config.dashboard_url()
    content: dict[str, Any] = {}
    subject, body = build(state, data, issues, content=content)
    if url:
        return summary.render(state, data, issues, content, url)
    return subject, body, html_body(body, content)


def run(send: bool = False, issues: Sequence[str] = ()) -> int:
    with core.person():
        state = storage.load()
        profile = person.need_profile(state)
        data = load()
        issues = list(issues)
        box = None
        try:
            box = connect(profile)
            scan_mailbox(state, data, box)
        except Exception as error:  # noqa: BLE001 - report failures through notifications
            message = f"Could not read the dedicated mailbox: {clean(error)}"
            if not any("mailbox" in issue.lower() for issue in issues):
                issues.append(message + f". If sign-in expired, run: {CLI} connect-gmail")
        subject, body, rich = render(state, data, issues)
        to = recipient(profile, data)
        if not send:
            print(f"To: {to}\nSubject: {subject}\n\n{body}", end="")
            return 0
        if box is None:
            raise RuntimeError("Cannot send the digest because the mailbox is unavailable.")
        message = EmailMessage()
        message["From"] = profile["email"]
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        message.add_alternative(rich, subtype="html")
        save(data)
        box.send(message)
        data["snapshot"] = snapshot(state)
        data["last_sent"] = time.time()
        save(data)
        print(f"Digest sent to {to}.")
        return 0


def set_recipient(address: str) -> int:
    address = address.strip()
    if not re.fullmatch(r"[^@\s<>,]+@[^@\s<>,]+\.[^@\s<>,]+", address):
        raise ValueError("Enter one email address for the weekly digest.")
    with core.person():
        data = load()
        data["recipient"] = address
        save(data)
    print(f"Weekly digest recipient: {address}")
    return 0


def dismiss(keys: list[str]) -> int:
    with core.person():
        data = load()
        dismissed = data.setdefault("dismissed", [])
        for key in keys:
            if not re.fullmatch(
                r"(?:mail-[0-9a-f]{8}|(?:form|complaint|bounced|form_blocked|id_wall|refused)-req-[0-9a-f]{8}(?:-reminder)?)",
                key,
            ):
                raise ValueError(f"Unknown digest item: {key}")
            if key.startswith("mail-") and key not in data.get("messages", {}):
                raise ValueError(f"Unknown digest item: {key}")
        for key in keys:
            if key not in dismissed:
                dismissed.append(key)
        save(data)
    print("Dismissed from future digests: " + ", ".join(keys))
    return 0


def fallback() -> None:
    token = os.environ.get("NTFY_TOKEN")
    topic = os.environ.get("NTFY_TOPIC")
    base = os.environ.get("NTFY_URL")
    if not token or not topic or not base:
        return
    request = urllib.request.Request(  # noqa: S310 - operator-set NTFY_URL
        f"{base.rstrip('/')}/{topic}",
        data=(
            "The weekly data broker digest could not be sent. "
            f"Check the scheduled job and reconnect Gmail if needed: {CLI} connect-gmail"
        ).encode(),
        headers={
            "Authorization": "Bearer " + token,
            "Title": "Data broker digest failed",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15):  # noqa: S310 - operator-set NTFY_URL
            pass
    except Exception as problem:  # noqa: BLE001 - report failures through notifications
        print(f"Fallback notification failed: {problem}")
