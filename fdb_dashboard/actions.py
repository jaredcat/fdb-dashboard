"""Signed, confirmed tracking actions for the weekly digest."""

import base64
import email
import email.policy
import hashlib
import hmac
import json
import os
import re
import signal
import time
import urllib.parse
from email.message import EmailMessage, Message
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

from fuck_data_brokers import clock, errors, records, regions, storage, tracker

from . import core
from .core import Unavailable

TTL = 30 * 86400


def enabled() -> bool:
    return bool(os.environ.get("PROMPT_TOKEN") and os.environ.get("PROMPT_PUBLIC_URL"))


def sign(purpose: str, value: str) -> str:
    secret = os.environ.get("PROMPT_TOKEN", "")
    if not secret:
        raise Unavailable("Confirmation links are not configured.", 503)
    return hmac.new(secret.encode(), (purpose + "\0" + value).encode(), hashlib.sha256).hexdigest()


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


def link(state: dict[str, Any], action: str, key: str, ref: str = "") -> str:
    request = state["requests"].get(ref)
    payload = {
        "action": action,
        "key": key,
        "ref": ref,
        "fingerprint": fingerprint(request),
        "expires": int(time.time()) + TTL,
    }
    body = encode(json.dumps(payload, separators=(",", ":")).encode())
    base = os.environ.get("PROMPT_PUBLIC_URL", "").rstrip("/")
    return f"{base}/p/data-brokers/{body}.{sign('data-brokers-link', body)}"


def decode(token: object) -> dict[str, Any]:
    try:
        if not isinstance(token, str) or len(token) > 2048:
            raise ValueError
        body, signature = token.split(".")
        expected = sign("data-brokers-link", body)
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, TypeError, UnicodeError):
        raise Unavailable("This confirmation link is invalid.") from None
    if payload["expires"] <= time.time():
        raise Unavailable("This confirmation link has expired. Use the latest digest.")
    return payload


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


def _find_email(box: Any, item: dict[str, Any]) -> EmailMessage | None:
    """The original message behind a scanned reply."""
    from fuck_data_brokers import addresses, gmail, mailapi

    from . import digest, mailbox

    mid = (item.get("message_id") or "").strip().strip("<>")
    stamp = int(item.get("time", 0))

    def matches(ident: object, sender: object, subject: object) -> bool:
        if mid:
            return str(ident or "").strip().strip("<>") == mid
        return addresses.sender(str(sender or "")) == item.get("sender") and digest.clean(
            subject
        ) == item.get("subject", "")

    def parse(raw: bytes) -> EmailMessage:
        return email.message_from_bytes(raw, policy=email.policy.default)

    if isinstance(box, gmail.Gmail):
        if mid:
            query = "in:anywhere rfc822msgid:" + mid
        else:
            query = f"in:anywhere after:{max(0, stamp - 1)} before:{stamp + 2}"
        params = urllib.parse.urlencode({"q": query, "includeSpamTrash": "true", "maxResults": 20})
        found = mailapi.request(box.host, box.base + "/messages?" + params, box.headers)
        for candidate in found.get("messages", []):
            path = box.base + "/messages/" + mailapi.message_id(candidate["id"])
            parsed = parse(box.download(path))
            if matches(parsed["Message-ID"], parsed["From"], parsed["Subject"]):
                return parsed
        return None

    since = max(0, stamp - 3600)
    listing = (
        box.messages(since, stamp + 3600) if isinstance(box, mailbox.Imap) else box.messages(since)
    )
    try:
        for sender, subject, ident, arrived, _, download in listing:
            if (mid or abs(arrived - stamp) <= 2) and matches(ident, sender, subject):
                return parse(download())
    finally:
        close = getattr(listing, "close", None)
        if close:
            close()
    return None


def view_email(payload: dict[str, Any]) -> dict[str, Any]:
    from fuck_data_brokers import gmail, person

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
            raise Unavailable(
                "Could not read the dedicated mailbox. Try again later.", 503
            ) from None

        if message is None:
            raise Unavailable("This email could not be found in the dedicated mailbox.", 404)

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


def process(token: object, confirm: bool = False) -> dict[str, Any]:
    """Handle a signed email link."""
    return process_payload(decode(token), confirm)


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


def process_payload(payload: dict[str, Any], confirm: bool = False) -> dict[str, Any]:
    """Handle an action; the dashboard passes payloads it has authenticated."""
    from . import digest

    if payload["action"] == "view":
        return view_email(payload)
    actor = payload.get("actor", "email link")
    with core.person():
        state = storage.load()
        data = digest.load()
        action = payload["action"]
        key = payload["key"]
        ref = payload["ref"]
        request = state["requests"].get(ref)
        active: set[str] = set()
        digest.build(state, data, active_keys=active)
        if key not in active:
            raise Unavailable(
                "This item has already been handled or is no longer waiting for action."
            )
        if ref and (
            not request
            or fingerprint(request) != payload["fingerprint"]
            or not regions.allowed(state, request)
        ):
            raise Unavailable(
                "This request has changed since the email was sent. Use the latest digest."
            )
        details: list[list[str]] = []
        waiting = False
        if ref:
            broker = state["brokers"].get(request["broker"], {})
            company = digest.clean(broker.get("name") or request["broker"])
            target = f"{company} [{ref}]"
            details.append(["Company", company])
            details.append(["Request", ref])
        else:
            item = data.get("messages", {}).get(key, {})
            target = digest.clean(item.get("subject") or "this email")

        if key.startswith("mail-"):
            item = data.get("messages", {}).get(key, {})
            details.append(["Email", digest.clean(item.get("subject") or "(no subject)")])
            if item.get("sender"):
                details.append(["From", digest.clean(item["sender"])])

        if action == "submit":
            if not request:
                raise Unavailable("This request no longer exists.")
            waiting = records.form_waiting(request)
            item = data.get("messages", {}).get(key, {})
            redirected = (
                key.startswith("mail-")
                and item.get("kind") == "use_form"
                and item.get("ref") == ref
            )
            if not waiting and not redirected:
                raise Unavailable("This request is no longer waiting for a form.")
            title = "Have you submitted this form?"
            message = (
                "Only confirm if you have already submitted the form on the company's website. "
                "This records the form as submitted and continues tracking the company's response. "
                "It does not submit a form or send an email."
            )
        elif action == "dismiss":
            title = "Dismiss this reminder?"
            reminders = {
                "click_link": "Confirm the request using the link in the company's email",
                "use_form": "Submit the form requested in the company's email",
                "wants_id": "Review the company's request for identification",
                "wants_details": "Review the company's request for additional information",
                "refused": "Review the company's refusal",
                "moved": "Review the company's suggested contact address",
            }
            if key.startswith("mail-"):
                kind = data.get("messages", {}).get(key, {}).get("kind")
                reminder_text = reminders.get(kind, "Review this email")
            elif key.startswith("form-"):
                reminder_text = "Submit the company's form"
            elif key.startswith("complaint-"):
                reminder_text = "Decide how to proceed with an unresolved request"
            else:
                reminder_text = {
                    "bounced": "Find another way to contact the company after an email bounced",
                    "form_blocked": "Resolve a problem with the company's form",
                    "id_wall": "Decide how to respond to the company's identification requirement",
                    "refused": "Decide how to respond to the company's refusal",
                }.get(key.split("-req-")[0], "Review this request")
            details.append(["Reminder", reminder_text])
            message = (
                "This reminder will be hidden from future weekly digests. "
                "Your request will keep its current status, and no email will be sent."
            )
        else:
            raise Unavailable("This confirmation link is invalid.")

        if not confirm:
            return {
                "title": title,
                "message": message,
                "details": details,
                "button": "Yes, I submitted the form" if action == "submit" else "Dismiss reminder",
            }

        if action == "submit":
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
                handled = state.setdefault("digest_dismissed", [])
                if key not in handled:
                    handled.append(key)
            record(state, "submit", key, ref, actor)
            storage.save(state)
            return {
                "title": "Form recorded as submitted",
                "message": f"The form for {target} is recorded as submitted. You can close this page.",
                "result": "The tool will continue tracking the company's response. You can close this page.",
                "details": details,
            }

        dismissed = data.setdefault("dismissed", [])
        if key not in dismissed:
            dismissed.append(key)
        digest.save(data)
        record(state, "handled" if payload.get("handled") else "dismiss", key, ref, actor)
        storage.save(state)
        return {
            "title": "Reminder dismissed",
            "message": f"The reminder for {target} will no longer appear in your digest. You can close this page.",
            "result": "This reminder will no longer appear in your weekly digest. You can close this page.",
            "details": details,
        }


class Handler(BaseHTTPRequestHandler):
    server_version = "data-brokers"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def reply(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/actions":
            self.reply(404, {"error": "not found"})
            return
        if not enabled() or not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(),
            ("Bearer " + sign("data-brokers-internal", "prompt")).encode(),
        ):
            self.reply(401, {"error": "unauthorized"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 4096:
                raise ValueError
            parsed = json.loads(self.rfile.read(length))
            if not isinstance(parsed, dict):
                raise TypeError
            data = cast("dict[str, Any]", parsed)
            if not isinstance(data.get("confirm", False), bool):
                raise TypeError
        except (ValueError, TypeError, UnicodeError):
            self.reply(400, {"error": "Invalid request."})
            return
        try:
            result = process(data.get("token"), data.get("confirm", False))
            self.reply(200, result)
        except Unavailable as error:
            self.reply(error.status, {"error": str(error)})
        except errors.Oops:
            self.reply(
                503,
                {"error": "The data broker tool is busy or unavailable. Try again in a moment."},
            )
        except Exception as error:  # noqa: BLE001 - return a retryable error to the prompt service
            print(f"Confirmation action failed: {type(error).__name__}", flush=True)
            self.reply(
                500,
                {"error": "The action could not be completed. Try again later."},
            )


def serve() -> int:
    def stop(*_: object) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)  # noqa: S104 - served to other containers
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0
