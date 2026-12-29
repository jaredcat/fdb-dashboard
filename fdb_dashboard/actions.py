"""Dashboard actions, original emails, and encoding helpers."""

import base64
import email
import email.policy
import hashlib
import json
import re
import urllib.parse
from email.message import EmailMessage, Message
from html.parser import HTMLParser
from typing import Any, cast

from fuck_data_brokers import clock, records, regions, storage, tracker

from . import core
from .core import Unavailable


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def fingerprint(request: dict[str, Any] | None) -> str:
    if not request:
        return ""
    value = [
        request.get("state"),
        request.get("reminded"),
        [line for line in request.get("log", []) if "form submitted" in line.lower()],
    ]
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:20]


class MailHTML(HTMLParser):
    """Convert an email's HTML to text while preserving its links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0
        self.anchors: list[tuple[str, int]] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "head", "title"):
            self.hidden += 1
        if tag == "body":
            self.hidden = 0
        if self.hidden:
            return
        if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "blockquote"):
            self.parts.append("\n")
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            try:
                parsed = urllib.parse.urlsplit(href)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    href = ""
            except ValueError:
                href = ""
            self.anchors.append((href, len(self.parts)))
            if href and href not in self.links:
                self.links.append(href)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head", "title"):
            self.hidden = max(0, self.hidden - 1)
            return
        if self.hidden:
            return
        if tag == "a" and self.anchors:
            href, start = self.anchors.pop()
            label = "".join(self.parts[start:]).strip()
            if href and href != label:
                self.parts.append(f" ({href})" if label else href)
        if tag in ("p", "div", "tr", "li", "h1", "h2", "h3", "h4", "blockquote"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def part_text(part: Message | None) -> str:
    if part is None:
        return ""
    payload = cast("bytes", part.get_payload(decode=True) or b"")
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def _parse_email(raw: bytes) -> EmailMessage:
    return email.message_from_bytes(raw, policy=email.policy.default)


def _matches_email(
    item: dict[str, Any], mid: str, ident: object, sender: object, subject: object
) -> bool:
    """Whether a mailbox message is the scanned reply `item`."""
    from fuck_data_brokers import addresses

    from . import digest

    if mid:
        return str(ident or "").strip().strip("<>") == mid
    return addresses.sender(str(sender or "")) == item.get("sender") and digest.clean(
        subject
    ) == item.get("subject", "")


def _find_listed(box: Any, item: dict[str, Any], mid: str, stamp: int) -> EmailMessage | None:
    from . import mailbox

    since = max(0, stamp - 3600)
    listing = (
        box.messages(since, stamp + 3600) if isinstance(box, mailbox.Imap) else box.messages(since)
    )
    try:
        for sender, subject, ident, arrived, _, download in listing:
            if (mid or abs(arrived - stamp) <= 2) and _matches_email(
                item, mid, ident, sender, subject
            ):
                return _parse_email(download())
    finally:
        close = getattr(listing, "close", None)
        if close:
            close()
    return None


def _find_email(box: Any, item: dict[str, Any]) -> EmailMessage | None:
    """The original message behind a scanned reply."""
    from fuck_data_brokers import gmail, mailapi

    mid = (item.get("message_id") or "").strip().strip("<>")
    stamp = int(item.get("time", 0))
    if not isinstance(box, gmail.Gmail):
        return _find_listed(box, item, mid, stamp)

    if mid:
        query = "in:anywhere rfc822msgid:" + mid
    else:
        query = f"in:anywhere after:{max(0, stamp - 1)} before:{stamp + 2}"
    params = urllib.parse.urlencode({"q": query, "includeSpamTrash": "true", "maxResults": 20})
    found = mailapi.request(box.host, box.base + "/messages?" + params, box.headers)
    for candidate in found.get("messages", []):
        path = box.base + "/messages/" + mailapi.message_id(candidate["id"])
        parsed = _parse_email(box.download(path))
        if _matches_email(item, mid, parsed["Message-ID"], parsed["From"], parsed["Subject"]):
            return parsed
    return None


def _load_email(profile: dict[str, Any], item: dict[str, Any]) -> tuple[EmailMessage, bool]:
    """The original message and whether it came from Gmail."""
    from fuck_data_brokers import gmail

    from . import digest

    try:
        box = digest.connect(profile)
        if (box.address or "").lower() != profile["email"].lower():
            raise Unavailable("The dedicated mailbox is not connected.", 503)
        on_gmail = isinstance(box, gmail.Gmail)
        message = _find_email(box, item)
    except Unavailable:
        raise
    except Exception as error:  # noqa: BLE001 - keep mailbox errors private
        print(f"Reading original email failed: {type(error).__name__}", flush=True)
        raise Unavailable("Could not read the dedicated mailbox. Try again later.", 503) from None

    if message is None:
        raise Unavailable("This email could not be found in the dedicated mailbox.", 404)
    return message, on_gmail


def _email_content(message: EmailMessage, on_gmail: bool) -> tuple[str, list[str]]:
    """The readable body and the links it does not already show."""
    plain = part_text(message.get_body(("plain",)))
    html_content = part_text(message.get_body(("html",)))
    parser = MailHTML()
    if html_content:
        parser.feed(html_content)
        parser.close()
    text = plain if plain.strip() else "".join(parser.parts)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n[ \t\u00a0]*\n(?:[ \t\u00a0]*\n)+", "\n\n", text).strip()
    limit = 100_000
    if len(text) > limit:
        text = (
            text[:limit]
            + "\n\n[This email was shortened. Open it in "
            + ("Gmail" if on_gmail else "your mailbox")
            + " to read the rest.]"
        )
    extra_links = [url for url in parser.links if url not in text][:50]
    return text, extra_links


def view_email(payload: dict[str, Any]) -> dict[str, Any]:
    from fuck_data_brokers import person

    from . import demo, digest

    key = payload["key"]
    with core.person():
        state = storage.load()
        profile = person.need_profile(state)
        item = digest.load().get("messages", {}).get(key, {})
        if not key.startswith("mail-") or not item or item.get("ignore"):
            raise Unavailable("This email is no longer available.")
        if demo.active():
            return demo.email_view(profile, item)

        message, on_gmail = _load_email(profile, item)
        text, extra_links = _email_content(message, on_gmail)
        attachments = [
            digest.clean(part.get_filename())
            for part in message.iter_attachments()
            if part.get_filename()
        ]
        details: list[list[str]] = [
            ["From", digest.clean(message["From"] or item.get("sender"))],
            ["To", profile["email"]],
        ]
        if message["Date"]:
            details.append(["Date", digest.clean(message["Date"])])
        if attachments:
            details.append(["Attachments", ", ".join(attachments)])
        return {
            "view": True,
            "title": digest.clean(message["Subject"] or item.get("subject") or "(no subject)"),
            "details": details,
            "email_text": text or "(This email has no text content.)",
            "extra_links": extra_links,
            "gmail_link": digest.mail_link(profile, item.get("message_id"), item.get("subject", ""))
            if on_gmail
            else "",
        }


def record(state: dict[str, Any], action: str, key: str, ref: str, actor: str) -> None:
    state.setdefault("dashboard_history", []).append(
        {
            "time": clock.now(),
            "action": action,
            "key": key,
            "ref": ref,
            "actor": actor,
        }
    )


def _check_action(payload: dict[str, Any], state: dict[str, Any], data: dict[str, Any]) -> Any:
    """The action's request, if the item is still waiting and unchanged."""
    from . import digest

    key = payload["key"]
    ref = payload["ref"]
    request = state["requests"].get(ref)
    active: set[str] = set()
    digest.build(state, data, active_keys=active)
    if key not in active:
        raise Unavailable("This item has already been handled or is no longer waiting for action.")
    if ref and (
        not request
        or fingerprint(request) != payload["fingerprint"]
        or not regions.allowed(state, request)
    ):
        raise Unavailable(
            "This request has changed since the dashboard was loaded. Refresh and try again."
        )
    return request


def _mail_item(data: dict[str, Any], key: str) -> Any:
    return data.get("messages", {}).get(key, {})


def _check_submit(payload: dict[str, Any], data: dict[str, Any], request: Any) -> bool:
    """Whether the request is waiting for a form; raises if it cannot be submitted."""
    key = payload["key"]
    if not request:
        raise Unavailable("This request no longer exists.")
    waiting = records.form_waiting(request)
    item = _mail_item(data, key)
    redirected = (
        key.startswith("mail-")
        and item.get("kind") == "use_form"
        and item.get("ref") == payload["ref"]
    )
    if not waiting and not redirected:
        raise Unavailable("This request is no longer waiting for a form.")
    return waiting


def _add_once(values: list[str], value: str) -> None:
    if value not in values:
        values.append(value)


def _record_submit(
    payload: dict[str, Any], state: dict[str, Any], request: dict[str, Any], waiting: bool
) -> None:
    key = payload["key"]
    now = clock.now()
    reminder = bool(request.get("reminded"))
    if waiting:
        request.pop("email_body", None)
    days = tracker.SILENCE_DAYS if reminder else tracker.first_wait(request["law"], now)
    request.update(
        state="sent",
        sent_at=request.get("sent_at") or now,
        due_at=now + days * clock.DAY,
    )
    words = "Reminder form" if reminder else "Form"
    records.log(
        request,
        f"{words} submitted. They have until {clock.day(request['due_at'])}.",
    )
    # Keep the dismissal with the request so both changes are saved together.
    if key.startswith("mail-"):
        _add_once(state.setdefault("digest_dismissed", []), key)
    record(state, "submit", key, payload["ref"], payload.get("actor", "dashboard"))
    storage.save(state)


def _record_dismiss(payload: dict[str, Any], state: dict[str, Any], data: dict[str, Any]) -> None:
    from . import digest

    key = payload["key"]
    _add_once(data.setdefault("dismissed", []), key)
    digest.save(data)
    action = "handled" if payload.get("handled") else "dismiss"
    record(state, action, key, payload["ref"], payload.get("actor", "dashboard"))
    storage.save(state)


def process_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Handle an action the dashboard has already authenticated."""
    from . import digest

    with core.person():
        state = storage.load()
        data = digest.load()
        action = payload["action"]
        request = _check_action(payload, state, data)
        waiting = False
        if action == "submit":
            waiting = _check_submit(payload, data, request)
            _record_submit(payload, state, request, waiting)
            return {"title": "Form recorded as submitted"}
        if action != "dismiss":
            raise Unavailable("This action is invalid.")
        _record_dismiss(payload, state, data)
        return {"title": "Reminder dismissed"}
