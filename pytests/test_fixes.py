"""Checks of reply teaching, complaint text, sending and mailbox access."""

import email.utils
import json
import os
import time
import unittest
from email.message import EmailMessage
from typing import Any, Self
from unittest import mock

from fuck_data_brokers import (
    clock,
    errors,
    inbound,
    laws,
    mailsettings,
    records,
    replies,
    roster,
    storage,
    tracker,
)
from test_dashboard import Base

from fdb_dashboard import actions, core, digest, mailbox, model, writes

ImapList = list[bytes]
ImapFetch = list[object]

RAW = (
    b"From: privacy@broker4.example.com\r\n"
    b"To: john@example.com\r\n"
    b"Subject: About req-00000004\r\n"
    b"Message-ID: <imap-1@broker4.example.com>\r\n"
    b"\r\n"
    b"Please confirm your request.\r\n"
)


class FakeImap:
    def __init__(self, stamp: float) -> None:
        self.stamp = stamp
        self.fetches: list[str] = []
        self.selected: list[tuple[str, bool]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def login(self, user: str, password: str) -> None:
        if (user, password) != ("john@example.com", "app-password"):
            raise AssertionError("Unexpected IMAP login.")

    def list(self) -> tuple[str, ImapList]:
        return "OK", []

    def select(self, folder: str, readonly: bool = False) -> tuple[str, ImapList]:
        self.selected.append((folder, readonly))
        return "OK", [b"1"]

    def search(self, *_: str) -> tuple[str, ImapList]:
        return "OK", [b"1"]

    def fetch(self, _numbers: bytes, what: str) -> tuple[str, ImapFetch]:
        self.fetches.append(what)
        date = time.strftime("%d-%b-%Y %H:%M:%S +0000", time.gmtime(self.stamp))
        if "HEADER" in what:
            head = RAW.split(b"\r\n\r\n")[0] + b"\r\n\r\n"
            return "OK", [
                (f'1 (INTERNALDATE "{date}" BODY[HEADER.FIELDS] {{{len(head)}}}'.encode(), head),
                b")",
            ]
        return "OK", [(b"1 (BODY[]<0> {1}", RAW), b")"]


class Fixes(Base):
    def setUp(self) -> None:
        super().setUp()
        for name in (
            "FDB_GMAIL_CLIENT_ID",
            "FDB_GMAIL_CLIENT_SECRET",
            "FDB_GMAIL_ACCESS_TOKEN",
            "FDB_SMTP_HOST",
            "FDB_SMTP_PASS",
            "FDB_IMAP_HOST",
            "FDB_IMAP_PASS",
            "FDB_IMAP_FOLDERS",
        ):
            os.environ.pop(name, None)
        patch = mock.patch.object(roster, "keep_current")
        patch.start()
        self.addCleanup(patch.stop)

    def smtp(self) -> None:
        with core.person():
            core.write_private(storage.record_file("gmail-credentials.json"), {})
            mailsettings.save(
                {
                    "email": "john@example.com",
                    "transport": "smtp",
                    "SMTP": {
                        "server": "smtp.example.com",
                        "security": "starttls",
                        "user": "john@example.com",
                    },
                    "IMAP": {
                        "server": "imap.example.com",
                        "security": "ssl",
                        "user": "john@example.com",
                    },
                },
                json.dumps({"SMTP": "app-password", "IMAP": "app-password"}),
            )

    def queue(self) -> None:
        with core.person():
            state = storage.load()
            state["mail"] = [
                {
                    "ref": "req-00000004",
                    "label": "reminder",
                    "subject": "Reminder",
                    "body": "Please.",
                }
            ]
            tracker.accept_letters_warning(state)
            storage.save(state)

    def send(self) -> dict[str, Any]:
        os.environ.pop("FDB_DASHBOARD_DEMO")
        try:
            return writes.run({"command": "send", "args": {"limit": 5}, "confirm": True})
        finally:
            os.environ["FDB_DASHBOARD_DEMO"] = "1"

    def test_teach_kinds(self) -> None:
        kinds = [kind for kind, _ in model.get()["teach_kinds"]]
        self.assertEqual(set(kinds), set(replies.MEANING) - {"unclear"})
        result = writes.run(
            {
                "command": "teach",
                "args": {"kind": "received", "phrase": "ticket opened for review"},
                "confirm": True,
            }
        )
        self.assertTrue(result["ok"], result)

    def test_complaint_keeps_link(self) -> None:
        with core.person():
            state = storage.load()
            request = state["requests"]["req-00000004"]
            request["reminded"] = time.time() - (tracker.SILENCE_DAYS + 1) * 86400
            regulator = {
                "ccpa": ("the regulator", "File at https://regulator.example.com/complain.")
            }
            with mock.patch.dict(laws.REGULATOR, regulator):
                found: list[dict[str, Any]] = []
                digest.build(state, digest.load(), structured=found)
        item = next(a for a in found if a["key"] == "complaint-req-00000004")
        self.assertIn("https://regulator.example.com/complain", item["description"])
        self.assertNotIn("/p/data-brokers/", item["description"])

    def test_send_without_mailbox(self) -> None:
        self.queue()
        result = self.send()
        self.assertFalse(result["ok"])
        self.assertIn("No mailbox is set up", result["message"])

        with core.person():
            mailsettings.save({"email": "john@example.com", "transport": "gmail", "client_id": "c"})
        with mock.patch.object(tracker, "send_all") as send_all:
            result = self.send()
        send_all.assert_not_called()
        self.assertIn("No mailbox is set up", result["message"])

    def test_send_is_not_interactive(self) -> None:
        self.queue()
        self.smtp()
        with mock.patch.object(tracker, "send_all", return_value=["req-00000004"]) as send_all:
            result = self.send()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["message"], "Sent 1 email.")
        self.assertEqual(result["result"]["sections"][0]["items"][0]["title"], "Harbor Lookup")
        self.assertIs(send_all.call_args.kwargs["interactive"], False)

    def test_imap_refresh_and_view(self) -> None:
        self.smtp()
        fake = FakeImap(time.time() - 60)
        os.environ.pop("FDB_DASHBOARD_DEMO")
        with (
            mock.patch.object(inbound, "reach", return_value=fake),
            mock.patch.object(inbound, "inbox", return_value=[]),
        ):
            self.assertEqual(model.refresh()["message"], "Mailbox checked for new replies.")
            key = digest.short_id("mail", "<imap-1@broker4.example.com>")
            view = actions.view_email({"action": "view", "key": key})
        self.assertIn("Please confirm", view["email_text"])
        self.assertEqual(view["gmail_link"], "")
        self.assertTrue(all(readonly for _, readonly in fake.selected))
        self.assertTrue(all("BODY.PEEK" in what for what in fake.fetches))

    def test_smtp_digest(self) -> None:
        self.smtp()
        message = EmailMessage()
        message["From"] = "john@example.com"
        message["To"] = "john@example.org"
        message.set_content("Digest")
        with core.person(), mock.patch("smtplib.SMTP") as smtp:
            box = digest.connect(storage.load()["profile"])
            self.assertIsInstance(box, mailbox.Imap)
            box.send(message)
        server = smtp.return_value
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("john@example.com", "app-password")
        server.send_message.assert_called_once_with(message)

    def test_graph_view(self) -> None:
        graph = mock.Mock(address="john@example.com")
        graph.messages.return_value = iter(
            [
                (
                    "privacy@broker4.example.com",
                    "About req-00000004",
                    "<m@x>",
                    time.time(),
                    "",
                    lambda: RAW,
                )
            ]
        )
        with core.person():
            data = digest.load()
            data["messages"]["mail-00000003"]["message_id"] = "<m@x>"
            digest.save(data)
        os.environ.pop("FDB_DASHBOARD_DEMO")
        with mock.patch.object(digest, "connect", return_value=graph):
            view = actions.view_email({"action": "view", "key": "mail-00000003"})
        self.assertIn("Please confirm", view["email_text"])

    def test_shared_gmail_secret(self) -> None:
        john, sam = self.people["john"]["home"], self.people["sam"]["home"]
        for home, client in ((john, "shared"), (sam, "other")):
            with core.person(home, shared=True):
                email = storage.load()["profile"]["email"]
                mailsettings.save({"email": email, "transport": "gmail", "client_id": client})
        os.environ.update(
            FDB_GMAIL_CLIENT_ID="shared",
            FDB_GMAIL_CLIENT_SECRET="instance",  # noqa: S106 - test value
            FDB_GMAIL_ACCESS_TOKEN="token",  # noqa: S106 - test value
        )
        with core.person(john, shared=True), core.person():
            self.assertEqual(os.environ.get("FDB_GMAIL_CLIENT_SECRET"), "instance")
            self.assertNotIn("FDB_GMAIL_ACCESS_TOKEN", os.environ)
        with core.person(sam, shared=True):
            self.assertNotIn("FDB_GMAIL_CLIENT_SECRET", os.environ)
            core.write_private(
                storage.record_file("gmail-credentials.json"),
                {"client_id": "other", "client_secret": "own"},
            )
        with core.person(sam, shared=True), core.person():
            self.assertEqual(os.environ.get("FDB_GMAIL_CLIENT_SECRET"), "own")
        self.assertEqual(os.environ["FDB_GMAIL_CLIENT_SECRET"], "instance")

    def test_match_followup_by_company_number(self) -> None:
        with core.person():
            state = storage.load()
            request = state["requests"]["req-00000004"]
            sender = "privacy@broker4.example.com"
            request["numbers"] = [{"number": "PRV-AB12CD34", "from": sender}]
            self.assertEqual(
                digest.match_request(state, sender, "Request ID: PRV-AB12CD34", "", []),
                "req-00000004",
            )
            self.assertEqual(
                digest.match_request(
                    state, "other@example.net", "Request ID: PRV-AB12CD34", "", []
                ),
                "",
            )

    def test_unsendable_password_stays_private(self) -> None:
        self.smtp()
        os.environ["FDB_SMTP_PASS"] = "pässword"  # noqa: S105 - test value
        with (
            core.person(),
            mock.patch.object(inbound, "reach") as reach,
            mock.patch("smtplib.SMTP") as smtp,
        ):
            box = digest.connect(storage.load()["profile"])
            with self.assertRaises(errors.Oops) as reading:
                list(box.messages(0))
            with self.assertRaises(errors.Oops) as sending:
                box.send(EmailMessage())
        reach.assert_not_called()
        smtp.assert_not_called()
        for caught in (reading, sending):
            self.assertIn("cannot sign in with", str(caught.exception))
            self.assertNotIn("codec", str(caught.exception))

    def test_ignored_repeat_adds_no_task(self) -> None:
        ref, sender = "req-00000004", "privacy@broker4.example.com"
        subject, words = f"Re: {ref}", "Please use our online form."
        now = clock.now()
        with core.person():
            state = storage.load()
            state["brokers"]["demo-4"].update(website="", rights_url="")
            request = state["requests"][ref]
            data: dict[str, Any] = {}

            def deliver(name: str, when: int, body: str = words, auto: bool = False) -> str:
                message = EmailMessage()
                message["Received"] = "by mail.example.com; " + email.utils.formatdate(when)
                message["From"], message["Subject"] = sender, subject
                message["Message-ID"] = f"<{name}@broker4.example.com>"
                if auto:
                    message["Auto-Submitted"] = "auto-replied"
                message.set_content(body)
                raw = message.as_bytes()
                inbound.read_message(
                    state, state["profile"], {ref: request}, set(), set(), ref, "ref", raw
                )
                box = mock.Mock()
                box.messages.return_value = [(sender, subject, name, when, "", lambda: raw)]
                digest.scan_mailbox(state, data, box)
                return digest.short_id("mail", name)

            def tasks() -> list[str]:
                found: list[dict[str, Any]] = []
                digest.build(state, data, structured=found)
                return [a["key"] for a in found if a["ref"] == ref and a["kind"] == "use_form"]

            first = deliver("first", now - 600, auto=True)
            self.assertIn("use_form", request["answers"])
            records.clear_mail(state, lambda m: m["ref"] == ref)
            request["answered_at"] = now - 300
            self.assertEqual(tasks(), [first])

            deliver("quick", now - 270)
            deliver("canned", now + 86400, auto=True)
            self.assertEqual(request["state"], "answered")
            self.assertEqual(tasks(), [first])

            linked = deliver(
                "linked", now + 90000, words + " https://broker4.example.com/optout", auto=True
            )
            self.assertEqual(tasks(), [first, linked])

            later = deliver("later", now + 3 * 86400)
            self.assertEqual(request["state"], "refused")
            self.assertEqual(tasks(), [first, linked, later])


if __name__ == "__main__":
    unittest.main()
