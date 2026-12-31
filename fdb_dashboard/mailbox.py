"""A person's mailbox over IMAP and SMTP, with the same interface as upstream's cloud clients."""

import contextlib
import email
import email.policy
import email.utils
import imaplib
import os
import smtplib
import time
from collections.abc import Callable, Generator, Iterator
from email.message import EmailMessage
from typing import Any, cast

from fuck_data_brokers import cloudmail, errors, inbound, mailsettings, outbound

HEADERS = "(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES)])"
LIMIT = 24 * 1024 * 1024
Message = tuple[str | None, str | None, str | None, float, str, Callable[[], bytes]]


def cloud(settings: dict[str, Any]) -> bool:
    return settings.get("transport") in cloudmail.PROVIDERS


def ready_to_send(profile: dict[str, Any]) -> bool:
    """Whether mail can go out without anyone typing a password or signing in."""
    settings = mailsettings.load(profile)
    if cloud(settings):
        token = os.environ.get(f"FDB_{settings['transport'].upper()}_ACCESS_TOKEN")
        return bool(token or settings.get("remember"))
    if not outbound.smtp_host(profile):
        return False
    outbound.check_sign_in(profile)
    return bool(mailsettings.password(profile, "SMTP"))


def _header(message: EmailMessage, name: str) -> str | None:
    value = message[name]
    return None if value is None else str(value)


class Imap:
    """Reads without marking anything as read, and sends the digest over SMTP."""

    def __init__(self, profile: dict[str, Any]) -> None:
        self.profile = profile
        self.address: str = profile["email"]
        self.host = inbound.imap_host(profile)
        self.options = mailsettings.endpoint(profile, "IMAP")
        self.password = mailsettings.password(profile, "IMAP", self.options)
        if not self.password:
            raise errors.Oops("No saved mailbox password. Run setup --mail smtp --remember.")

    @contextlib.contextmanager
    def _session(self) -> Generator[Any]:
        # Python's own error for a password it cannot send quotes part of it.
        mailsettings.sendable(self.password)
        try:
            with inbound.reach(None, self.host, self.options) as box:
                box.login(self.options["user"], self.password)
                yield box
        except imaplib.IMAP4.error as problem:
            raise errors.Oops("The mailbox refused the connection.") from problem

    def _folders(self, box: Any) -> list[str]:
        folders = [inbound.imap_folder(name) for name in inbound.mail_folders()]
        if "FDB_IMAP_FOLDERS" not in os.environ:
            folders += inbound.junk_folders(box)
        return folders

    def _download(self, box: Any, number: bytes) -> bytes:
        parts: list[Any] = box.fetch(number, f"(BODY.PEEK[]<0.{LIMIT + 1}>)")[1] or []
        raw: Any = next(
            (cast("tuple[Any, Any]", part)[1] for part in parts if isinstance(part, tuple)), None
        )
        if not isinstance(raw, bytes) or len(raw) > LIMIT:
            raise errors.Oops("The mailbox did not return the requested message.")
        return raw

    def _read(self, box: Any, item: tuple[bytes, bytes]) -> Message | None:
        try:
            head = email.message_from_bytes(item[1], policy=email.policy.default)
            arrived = imaplib.Internaldate2tuple(item[0])
            sender, subject = _header(head, "From"), _header(head, "Subject")
            ident = _header(head, "Message-ID")
            thread = " ".join(
                str(value)
                for name in ("In-Reply-To", "References")
                for value in head.get_all(name, ())
            )
        except (ValueError, TypeError, LookupError, AttributeError):
            return None
        if arrived is None:
            return None
        number = item[0].split()[0]
        stamp = time.mktime(arrived)
        return sender, subject, ident, stamp, thread, lambda: self._download(box, number)

    def _search(self, box: Any, folder: str, criteria: list[str]) -> Iterator[Message]:
        if box.select(folder, readonly=True)[0] != "OK":
            return
        status, found = box.search(None, *criteria)
        numbers: list[bytes] = (found[0] or b"").split() if status == "OK" else []
        for start in range(0, len(numbers), 500):
            items: list[Any] = box.fetch(b",".join(numbers[start : start + 500]), HEADERS)[1] or []
            for item in items:
                if not isinstance(item, tuple):
                    continue
                message = self._read(box, cast("tuple[bytes, bytes]", item))
                if message:
                    yield message

    def messages(self, since: float, until: float | None = None) -> Iterator[Message]:
        criteria = ["SINCE", inbound.imap_day(since)]
        if until is not None:
            criteria += ["BEFORE", inbound.imap_day(until + 3 * 86400)]
        with self._session() as box:
            for folder in self._folders(box):
                for message in self._search(box, folder, criteria):
                    if message[3] >= since and (until is None or message[3] <= until):
                        yield message

    def send(self, message: EmailMessage) -> None:
        if not outbound.smtp_host(self.profile):
            raise errors.Oops("No sending server is configured for this mailbox.")
        outbound.check_sign_in(self.profile)
        options = mailsettings.endpoint(self.profile, "SMTP")
        password = mailsettings.password(self.profile, "SMTP", options)
        if not password:
            raise errors.Oops("No saved sending password. Run setup --mail smtp --remember.")
        mailsettings.sendable(password)
        if "Date" not in message:
            message["Date"] = email.utils.formatdate()
        if "Message-ID" not in message:
            message["Message-ID"] = email.utils.make_msgid(domain=self.address.rsplit("@", 1)[-1])
        host, port = options["host"], options["port"]
        context = mailsettings.context(options)
        server = (
            smtplib.SMTP_SSL(host, port, local_hostname="localhost", timeout=60, context=context)
            if options["implicit"]
            else smtplib.SMTP(host, port, local_hostname="localhost", timeout=60)
        )
        with server:
            if not options["implicit"]:
                server.starttls(context=context)
            server.login(options["user"], password)
            server.send_message(message)
