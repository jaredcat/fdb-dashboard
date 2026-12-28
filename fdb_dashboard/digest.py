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


def _sent_by(broker: dict[str, Any], sender: str, domain: str) -> bool:
    own = inbound.own_domains(broker)
    return bool(
        (domain and any(inbound.under(domain, d) for d in own))
        or (inbound.platform(sender) and any(domain.split(".")[0] == d.split(".")[0] for d in own))
    )


def _mentioned_in(broker: dict[str, Any], combined: str) -> bool:
    own = inbound.own_domains(broker)
    name = inbound.core_name(broker.get("name"))
    return any(
        re.search(r"(?<![\w.-])(?:www\.)?" + re.escape(d) + r"(?![\w.-])", combined) for d in own
    ) or (len(name) >= 5 and name in inbound.core_name(combined))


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
    matches: list[str] = [
        ref
        for ref, request in sent.items()
        if _sent_by(state["brokers"][request["broker"]], sender, domain)
    ]
    if len(matches) == 1:
        return matches[0]

    # Some support platforms send from a different domain and omit the reference.
    combined = (subject + "\n" + body).lower()
    matches = [
        ref
        for ref, request in sent.items()
        if _mentioned_in(state["brokers"][request["broker"]], combined)
    ]
    return matches[0] if len(matches) == 1 else ""


def _read_reply(
    state: dict[str, Any], sender: str, subject: str | None, raw: bytes
) -> tuple[str, str, str] | None:
    """The request, kind and form link of a reply, or None if it should be ignored."""
    form = ""
    try:
        message = email.message_from_bytes(raw, policy=email.policy.default)
        text = inbound.message_text(message)
        ref = match_request(state, sender, subject or "", text, inbound.quoted_ids(message))
        domain = addresses.plain_domain(sender)
        if not ref and inbound.under(domain, "google.com"):
            return None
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
            form = formcheck.form_link(text, broker, state["profile"], ref)
    except (ValueError, LookupError, TypeError, AttributeError):
        ref = ""
        kind = "unclear"
    if sender.split("@")[0] in inbound.DAEMONS:
        kind = "bounced"
    return ref, kind, form


def scan_mailbox(state: dict[str, Any], data: dict[str, Any], box: Any) -> None:
    mine = {a.lower() for a in person.own_emails(state["profile"])}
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
        reply = _read_reply(state, sender, subject, download())
        if reply is None:
            cache[key] = {"ignore": True}
            continue
        ref, kind, form = reply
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


REPLY_ACTIONS = {
    "click_link": (
        "Confirm this request if the link in the original email belongs to the broker. "
        "Confirmation links can expire quickly."
    ),
    "use_form": "The broker asks you to use its online form.",
    "wants_id": "The broker asks for additional personal information. Review the request before sharing anything.",
    "wants_details": "The broker asks for additional personal information. Review the request before sharing anything.",
    "refused": "The broker refused the request. Review its response.",
    "moved": "The broker suggested another contact address. Verify it on the broker's website.",
}
QUIET_REPLIES = ("received", "done", "no_record", "suppressed", "delayed")
ATTENTION = {
    "bounced": "The email bounced. Find another contact address or form on the broker's website.",
    "form_blocked": "This request is on hold because of a form problem. Check the broker's privacy page.",
    "id_wall": "The broker requires an identity document. Decide whether to file a complaint or stop this request.",
    "refused": "The broker refused again. Decide whether to file a complaint or stop this request.",
}


def _description(details: list[str], shown: list[str], kind: str) -> str:
    words = [
        d
        for d in shown
        if ("://" not in d or (kind == "complaint" and d in details[:2]))
        and not d.startswith(("From:", "Subject:"))
        and CLI not in d
    ]
    return " ".join(words)


def _form_submitted_after(request: dict[str, Any], item: dict[str, Any]) -> bool:
    arrived = datetime.datetime.fromtimestamp(item.get("time", 0), datetime.UTC).date().isoformat()
    return any(
        "form submitted" in line.lower() and line[:10] > arrived for line in request.get("log", [])
    )


def _covered_by_request(request: dict[str, Any], kind: Any) -> bool:
    if kind == "bounced":
        return True  # The request's current state covers bounces.
    # The tool drafted a response or the request is refused.
    return kind in ("wants_id", "wants_details", "refused") and request["state"] in (
        "answered",
        "refused",
    )


class _Digest:
    """Collects the actions of one weekly digest and renders them."""

    def __init__(
        self,
        state: dict[str, Any],
        data: dict[str, Any],
        active_keys: set[str] | None,
        structured: list[dict[str, Any]] | None,
    ) -> None:
        from . import actions as confirmations

        self.state = state
        self.data = data
        self.profile = person.need_profile(state)
        self.requests = state["requests"]
        self.brokers = state.get("brokers", {})
        self.skipped = set(state.get("skip", ()))
        self.dismissed = set(data.get("dismissed", [])) | set(state.get("digest_dismissed", []))
        self.confirmations = confirmations
        self.links = confirmations.enabled()
        self.active_keys = active_keys
        self.structured = structured
        self.actions: list[tuple[str, str, list[str]]] = []
        self.seen: set[str] = set()
        self.now = time.time()
        self.automatic = os.environ.get("FDB_SCHEDULED_SEND", "false").lower() == "true"
        self.pending: list[dict[str, Any]] = []

    def submit_link(self, key: str, ref: str, command: str | None = None) -> str:
        if self.links:
            return "I submitted the form: " + self.confirmations.link(
                self.state, "submit", key, ref
            )
        return f"After submitting: {CLI} {command}" if command else ""

    def dismiss_link(self, key: str, ref: str, label: str, command: str) -> str:
        if self.links:
            return f"{label}: " + self.confirmations.link(self.state, "dismiss", key, ref)
        return f"{command}: {CLI} digest-done {key}"

    def active(self, request: dict[str, Any]) -> bool:
        return (
            request["broker"] not in self.skipped
            and not self.brokers.get(request["broker"], {}).get("left_out")
            and regions.allowed(self.state, request)
        )

    def label(self, request: dict[str, Any]) -> str:
        name = clean(self.brokers.get(request["broker"], {}).get("name") or request["broker"])
        return f"{name} [{request['ref']}]"

    def add(
        self,
        key: str,
        title: str,
        details: list[str],
        ref: str = "",
        kind: str = "",
        form: str = "",
        can_submit: bool = False,
    ) -> None:
        if key in self.seen:
            return
        self.seen.add(key)
        hidden = key in self.dismissed
        shown = [d for d in details if d]
        if self.structured is not None:
            self.structured.append(
                {
                    "key": key,
                    "ref": ref or "",
                    "title": title,
                    "kind": kind,
                    "description": _description(details, shown, kind),
                    "form": form,
                    "can_submit": can_submit,
                    "dismissed": hidden,
                    "fingerprint": self.confirmations.fingerprint(self.requests.get(ref)),
                }
            )
        if hidden:
            return
        self.actions.append((key, title, shown))
        if self.active_keys is not None:
            self.active_keys.add(key)

    def add_forms(self) -> set[str]:
        forms = records.forms_waiting(self.state)
        for request in forms:
            ref = request["ref"]
            url = safe_url(formcheck.request_form(self.state, request))
            form_key = "form-" + ref + ("-reminder" if request.get("reminded") else "")
            self.add(
                form_key,
                self.label(request) + ": submit a form",
                [
                    "The email bounced. Find another way to submit the request."
                    if request.get("bounced_to")
                    else "This broker requires its own form.",
                    url or "No form address is recorded. Check the broker's privacy page.",
                    self.submit_link(form_key, ref, f"sent {ref}"),
                    self.dismiss_link(
                        form_key, ref, "Dismiss this reminder", "To dismiss this reminder"
                    ),
                ],
                ref,
                "form",
                url,
                True,
            )
        return {r["ref"] for r in forms}

    def stale_reply(
        self,
        item: dict[str, Any],
        request: dict[str, Any],
        later: list[dict[str, Any]],
        form_refs: set[str],
    ) -> bool:
        if not self.active(request) or request["state"] in CLOSED:
            return True
        ref = item.get("ref")
        if any(other.get("ref") == ref and other.get("kind") in CLOSED for other in later):
            return True
        kind = item.get("kind")
        if kind == "use_form":
            return ref in form_refs or _form_submitted_after(request, item)
        return _covered_by_request(request, kind)

    def reply_form(self, item: dict[str, Any], request: dict[str, Any]) -> str:
        return safe_url(item.get("form")) or safe_url(formcheck.request_form(self.state, request))

    def reply_details(self, key: str, item: Any, request: Any) -> list[str]:
        ref = item.get("ref")
        kind = item.get("kind")
        action = REPLY_ACTIONS.get(
            kind, "Review this email; the tool could not determine whether it needs action."
        )
        details = [action, f"From: {item['sender']}", f"Subject: {item['subject']}"]
        wants_form = bool(request) and kind == "use_form"
        if wants_form:
            details.append(self.reply_form(item, request))
        if self.links:
            details.append(
                "View original email: "
                + self.confirmations.link(self.state, "view", key, ref or "")
            )
        else:
            details.append(mail_link(self.profile, item.get("message_id"), item.get("subject", "")))
        if self.links and wants_form:
            details.append(self.submit_link(key, ref))
        details.append(
            self.dismiss_link(
                key,
                ref,
                "Mark as handled" if kind == "click_link" else "Dismiss this reminder",
                "When handled",
            )
        )
        return details

    def add_reply(self, key: str, item: Any, request: Any) -> None:
        kind = item.get("kind")
        details = self.reply_details(key, item, request)
        title = self.label(request) if request else "Unmatched email"
        form = ""
        if request and kind in ("use_form", "bounced", "refused", "moved", "wants_id"):
            form = self.reply_form(item, request)
        self.add(
            key,
            title + ": review reply",
            details,
            item.get("ref") if request else "",
            kind or "unclear",
            form,
            bool(request) and (kind == "use_form" or records.form_waiting(request)),
        )

    def add_replies(self, form_refs: set[str]) -> None:
        messages = sorted(
            (
                (key, item)
                for key, item in self.data.get("messages", {}).items()
                if not item.get("ignore")
            ),
            key=lambda pair: pair[1].get("time", 0),
        )
        items = [item for _, item in messages]
        for index, (key, item) in enumerate(messages):
            ref = item.get("ref")
            request = self.requests.get(ref)
            if ref and not request:
                continue
            if request and self.stale_reply(item, request, items[index + 1 :], form_refs):
                continue
            if item.get("kind") not in QUIET_REPLIES:
                self.add_reply(key, item, request)

    def add_attention(self) -> None:
        for request in self.requests.values():
            ref = request["ref"]
            if not self.active(request) or request["state"] not in ATTENTION:
                continue
            key = f"{request['state']}-{ref}"
            url = safe_url(addresses.form_url(self.brokers[request["broker"]]))
            self.add(
                key,
                self.label(request) + ": needs attention",
                [
                    ATTENTION[request["state"]],
                    url,
                    self.dismiss_link(
                        key, ref, "Dismiss this reminder", "To dismiss this reminder"
                    ),
                ],
                ref,
                request["state"],
                url,
            )

    def add_complaints(self) -> None:
        for complaint in complaints(self.state):
            ref = complaint["ref"]
            request = self.requests[ref]
            if not self.active(request) or any(
                k.endswith("-" + ref) for k in self.seen - self.dismissed
            ):
                continue
            key = "complaint-" + ref
            self.add(
                key,
                self.label(request) + ": no resolution",
                [
                    f"The broker {complaint['why']}.",
                    f"You can complain to {complaint['regulator']}. {clean(complaint['how'])}"
                    if complaint["regulator"]
                    else clean(complaint["how"]),
                    self.dismiss_link(
                        key, ref, "Dismiss this reminder", "To dismiss this reminder"
                    ),
                ],
                ref,
                "complaint",
            )

    def needs_sending(self, item: dict[str, Any], held: dict[str, str]) -> bool:
        if not self.automatic or item["ref"] in held:
            return True
        return item["label"] == "request" and bool(
            self.requests[item["ref"]].get("regional_batch")
            or tracker.needs_letters_warning(self.state)
        )

    def add_pending(self) -> None:
        self.pending = [
            item for item in records.unsent(self.state) if self.active(self.requests[item["ref"]])
        ]
        held = tracker.held(self.state)
        failed = [item for item in self.pending if self.requests[item["ref"]].get("send_refused")]
        manual = [item for item in self.pending if self.needs_sending(item, held)]
        if manual:
            self.add(
                "pending-mail",
                f"{len(manual)} email(s) waiting for you to send",
                [
                    f"Review: {CLI} pages",
                    f"Send: {CLI} send --limit 20",
                ],
                kind="pending",
            )
        if failed:
            self.add(
                "failed-mail",
                f"{len(failed)} email(s) were refused by the mail server",
                [
                    ", ".join(self.label(self.requests[item["ref"]]) for item in failed),
                    f"Review and retry: {CLI} send",
                ],
                kind="failed",
            )

    def action_lines(self) -> list[str]:
        if not self.actions:
            return ["No manual actions needed this week."]
        lines = [f"ACTION NEEDED ({len(self.actions)})"]
        for number, (_, title, details) in enumerate(self.actions, 1):
            lines.extend(["", f"{number}. {title}"])
            lines.extend("   " + detail for detail in details)
        return lines

    def changes(self, previous: Any, words: dict[str, str]) -> list[str]:
        changes: list[str] = []
        drafts = 0
        cutoff = (
            datetime.datetime.fromtimestamp(self.now - 7 * 86400, datetime.UTC).date().isoformat()
        )
        for ref, request in self.requests.items():
            if previous is not None:
                changed = previous.get(ref) != request.get("state")
            else:
                changed = any(line[:10] >= cutoff for line in request.get("log", []))
            if not changed:
                continue
            if request.get("state") == "draft" and request.get("via") != "form":
                drafts += 1
            else:
                changes.append(f"- {self.label(request)}: {words.get(ref, request['state'])}")
        if drafts:
            changes.append(f"- Draft emails: {drafts}")
        return changes or ["- No changes."]

    def add_footer(self, lines: list[str]) -> None:
        body = "\n".join(lines)
        if self.links:
            lines.append("Action links open a confirmation page and expire after 30 days.")
        if CLI in body:
            lines.append("Run commands in the dashboard environment.")
        lines.append(f"Dedicated mailbox: {self.profile['email']}")

    def render(self, content: dict[str, Any] | None) -> tuple[str, str]:
        words = tracker.request_states(self.state)
        counts: dict[str, int] = {}
        for value in words.values():
            counts[value] = counts.get(value, 0) + 1

        previous = self.data.get("snapshot")
        changes = self.changes(previous, words)
        notes: list[str] = []
        if self.automatic and self.pending:
            notes.append(
                f"{len(self.pending)} email(s) remain queued; automatic sending is enabled for the weekly run."
            )

        lines = self.action_lines()
        lines.extend(
            [
                "",
                "CHANGES SINCE THE LAST DIGEST"
                if previous is not None
                else "CHANGES IN THE LAST 7 DAYS",
            ]
        )
        lines.extend(changes)
        lines.extend(["", f"OVERALL STATUS ({len(self.requests)} requests)"])
        lines.extend(f"- {value}: {count}" for value, count in sorted(counts.items()))
        lines.extend("- " + note for note in notes)
        lines.append("")
        self.add_footer(lines)

        if content is not None:
            content.update(
                actions=self.actions,
                changes=changes,
                changes_title=(
                    "Changes since the last digest"
                    if previous is not None
                    else "Changes in the last 7 days"
                ),
                total=len(self.requests),
                counts=counts,
                notes=notes,
                footer=body_footer(lines),
            )
        subject = (
            f"Data broker weekly digest: {len(self.actions)} action(s) needed"
            if self.actions
            else "Data broker weekly digest: no action needed"
        )
        return subject, "\n".join(lines) + "\n"


def build(
    state: dict[str, Any],
    data: dict[str, Any],
    issues: Sequence[str] = (),
    active_keys: set[str] | None = None,
    content: dict[str, Any] | None = None,
    structured: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    digest = _Digest(state, data, active_keys, structured)
    for issue in issues:
        digest.add(short_id("issue", issue), "Check the weekly run", [issue], kind="issue")
    digest.add_replies(digest.add_forms())
    digest.add_attention()
    digest.add_complaints()
    digest.add_pending()
    return digest.render(content)


def body_footer(lines: list[str]) -> list[str]:
    last_blank = max(index for index, line in enumerate(lines) if not line)
    return lines[last_blank + 1 :]


def _anchor(url: str, text: str) -> str:
    return (
        f'<a href="{html.escape(url, quote=True)}" '
        f'style="color:#1d4ed8;text-decoration:underline;">{html.escape(text)}</a>'
    )


def _linked(text: str) -> str:
    parts = re.split(r"(https?://\S+)", text)
    return "".join(
        _anchor(part, part) if index % 2 else html.escape(part) for index, part in enumerate(parts)
    )


def _section(title: str) -> str:
    return (
        '<h2 style="margin:28px 0 12px;font-size:17px;line-height:1.3;'
        f'font-weight:600;color:#111827;">{html.escape(title)}</h2>'
    )


def _heading(title: str) -> str:
    esc = html.escape
    match = re.fullmatch(r"(.+) \[(req-[0-9a-f]{8})\]: (.+)", title)
    if not match:
        return (
            '<h3 style="margin:0 0 12px;font-size:16px;line-height:1.4;'
            f'font-weight:600;color:#111827;">{esc(title)}</h3>'
        )
    company, ref, task = match.groups()
    return (
        '<h3 style="margin:0 0 3px;font-size:16px;line-height:1.4;'
        f'font-weight:600;color:#111827;">{esc(company)}</h3>'
        '<div style="margin:0 0 12px;font-size:13px;color:#6b7280;">'
        f"{esc(task[:1].upper() + task[1:])} &nbsp;·&nbsp; {esc(ref)}</div>"
    )


def _button(label: str, url: str) -> str:
    style = (
        "display:inline-block;margin:0 6px 6px 0;padding:8px 12px;"
        "border-radius:6px;font-size:13px;line-height:1.3;"
        "font-weight:600;text-decoration:none;"
    )
    if label != "Dismiss this reminder":
        style += "background:#1d4ed8;border:1px solid #1d4ed8;color:#ffffff;"
    else:
        style += "background:#ffffff;border:1px solid #d1d5db;color:#374151;"
    return f'<a href="{html.escape(url, quote=True)}" style="{style}">{html.escape(label)}</a>'


def _url_line(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.netloc in ("mail.google.com", "accounts.google.com"):
        rendered = _anchor(url, "View original email in Gmail")
    else:
        rendered = (
            _anchor(url, "Open broker website")
            + '<span style="color:#6b7280;font-size:13px;"> &nbsp;'
            + html.escape(parsed.netloc)
            + "</span>"
        )
    return f'<div style="margin:0 0 8px;">{rendered}</div>'


def _detail(detail: str) -> str:
    esc = html.escape
    if detail.startswith("View original email: "):
        url = detail.removeprefix("View original email: ")
        return '<div style="margin:0 0 8px;">' + _anchor(url, "View original email") + "</div>"
    if re.fullmatch(r"https?://\S+", detail):
        return _url_line(detail)
    if detail.startswith(("From: ", "Subject: ")):
        key, value = detail.split(": ", 1)
        return (
            '<div style="margin:0 0 4px;font-size:13px;color:#6b7280;">'
            f'<span style="font-weight:600;">{esc(key)}:</span> {esc(value)}</div>'
        )
    if CLI in detail:
        return (
            '<div style="margin:8px 0 0;font-size:13px;color:#374151;">'
            + _linked(detail)
            + "</div>"
        )
    return f'<div style="margin:0 0 10px;color:#374151;">{_linked(detail)}</div>'


def _card(title: str, details: list[str]) -> str:
    card = [_heading(title)]
    buttons: list[str] = []
    for detail in details:
        action = re.fullmatch(
            r"(I submitted the form|Dismiss this reminder|Mark as handled): (https?://\S+)",
            detail,
        )
        if action:
            buttons.append(_button(action[1], action[2]))
        else:
            card.append(_detail(detail))
    if buttons:
        card.append(
            '<div style="margin-top:14px;padding-top:12px;'
            'border-top:1px solid #f0f0f0;">' + "".join(buttons) + "</div>"
        )
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="width:100%;border-collapse:separate;margin:0 0 12px;">'
        '<tr><td style="padding:16px;background:#ffffff;border:1px solid #e5e7eb;'
        "border-radius:8px;font-size:14px;line-height:1.5;overflow-wrap:anywhere;"
        'word-break:break-word;">' + "".join(card) + "</td></tr></table>"
    )


def _table(rows: list[tuple[str, str]]) -> str:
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


def _change_row(change: str) -> tuple[str, str]:
    esc = html.escape
    match = re.fullmatch(r"- (.+) \[(req-[0-9a-f]{8})\]: (.+)", change)
    if not match:
        return esc(change.removeprefix("- ")), ""
    company, ref, status = match.groups()
    return (
        f'<span style="font-weight:600;color:#111827;">{esc(company)}</span>'
        f'<br><span style="font-size:12px;color:#6b7280;">{esc(ref)}</span>',
        esc(status[:1].upper() + status[1:]),
    )


def html_body(content: dict[str, Any]) -> str:
    """Render the digest as a lightly styled email with inline styles."""
    esc = html.escape
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif"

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
        output.append(_section(f"Action needed ({len(actions)})"))
    else:
        output.append(
            '<p style="margin:24px 0 0;padding:14px 16px;background:#f0fdf4;'
            'border:1px solid #dcfce7;border-radius:8px;color:#166534;">'
            "No manual actions needed this week.</p>"
        )
    output.extend(_card(title, details) for _, title, details in actions)

    output.extend(
        [
            _section(content["changes_title"]),
            _table([_change_row(change) for change in content["changes"]]),
            _section(f"Overall status ({content['total']} requests)"),
        ]
    )
    status_rows = [
        (esc(value[:1].upper() + value[1:]), f"<strong>{count}</strong>")
        for value, count in sorted(content["counts"].items())
    ]
    if status_rows:
        output.append(_table(status_rows))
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
    return subject, body, html_body(content)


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
    if not re.fullmatch(r"[^@\s<>,]+@[^@\s<>,][^@.\s<>,]*\.[^@\s<>,]+", address):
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
