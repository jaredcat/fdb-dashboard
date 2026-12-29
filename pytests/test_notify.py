"""Checks of per-person and operator notifications."""

import json
import os
from typing import Any
from unittest import mock

from fuck_data_brokers import storage
from test_admin import Managed
from test_dashboard import Base

from fdb_dashboard import core, digest, notify


class Reply:
    def __enter__(self) -> "Reply":
        return self

    def __exit__(self, *_: object) -> None:
        return None


class Capture:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bytes, dict[str, str]]] = []

    def __call__(self, request: Any, timeout: int = 0) -> Reply:
        headers = {key: request.get_header(key) for key in request.headers}
        self.calls.append((request.full_url, request.data or b"", headers))
        return Reply()


def person_body(**changes: object) -> dict[str, Any]:
    body: dict[str, Any] = {
        "transport": "ntfy",
        "url": "https://ntfy.example.com",
        "topic": "john",
        "token": "person-token",
        "events": {
            "mailbox_expired": True,
            "actionable_reply": True,
            "job_failed": True,
            "run_summary": True,
        },
    }
    body.update(changes)
    return body


class PersonNotify(Base):
    def setUp(self) -> None:
        super().setUp()
        os.environ["FDB_DASHBOARD_DEMO"] = "0"
        self.start()
        self.cookie = self.login()

    def test_save_and_hide_token(self) -> None:
        self.assertEqual(self.request("/api/people/john/notify")[0], 401)
        saved = self.request("/api/people/john/notify", person_body(), self.cookie)[1]
        self.assertEqual(saved["transport"], "ntfy")
        self.assertTrue(saved["token_set"])
        self.assertNotIn("person-token", json.dumps(saved))
        shown = self.request("/api/people/john/notify", cookie=self.cookie)[1]
        self.assertTrue(shown["token_set"])
        self.assertNotIn("token", shown)

    def test_transport_dispatch(self) -> None:
        capture = Capture()
        with mock.patch("urllib.request.urlopen", capture), core.person():
            notify.save_settings(person_body())
            notify.notify_person("job_failed", "Title", "Body", slug="john")
            notify.save_settings(
                person_body(transport="gotify", url="https://gotify.example.com", topic="")
            )
            notify.notify_person("job_failed", "Title", "Body", slug="john")
            notify.save_settings(
                person_body(
                    transport="webhook",
                    url="https://hooks.example.com/fdb",
                    topic="",
                    token="hook-token",  # noqa: S106 - test token
                )
            )
            notify.notify_person("job_failed", "Title", "Body", slug="john")
        self.assertEqual(len(capture.calls), 3)
        self.assertTrue(capture.calls[0][0].endswith("/john"))
        self.assertIn("/message?", capture.calls[1][0])
        self.assertEqual(json.loads(capture.calls[2][1])["event"], "job_failed")

    def test_toggle_off_sends_nothing(self) -> None:
        capture = Capture()
        events = person_body()["events"]
        events["job_failed"] = False
        with mock.patch("urllib.request.urlopen", capture), core.person():
            notify.save_settings(person_body(events=events))
            notify.job_failed("nope")
        self.assertEqual(capture.calls, [])

    def test_scan_error_once_and_action_dedup(self) -> None:
        capture = Capture()
        with mock.patch("urllib.request.urlopen", capture), core.person():
            notify.save_settings(person_body())
            notify.mailbox_failed("Mailbox down")
            notify.mailbox_failed("Mailbox down")
            state = storage.load()
            data = digest.load()
            notify.after_scan(state, data)
            first = len(capture.calls)
            notify.after_scan(state, data)
        mailbox = [call for call in capture.calls if b"Mailbox down" in call[1]]
        self.assertEqual(len(mailbox), 1)
        self.assertEqual(len(capture.calls), first)

    def test_user_failure_stays_off_operator_channel(self) -> None:
        capture = Capture()
        os.environ["NOTIFY_TRANSPORT"] = "webhook"
        os.environ["NOTIFY_URL"] = "https://hooks.example.com/owner"
        with mock.patch("urllib.request.urlopen", capture), core.person():
            notify.save_settings(
                person_body(transport="webhook", url="https://hooks.example.com/john")
            )
            notify.job_failed("user problem")
            notify.mailbox_failed("reconnect gmail")
        urls = [call[0] for call in capture.calls]
        self.assertTrue(urls)
        self.assertTrue(all("owner" not in url for url in urls))
        os.environ.pop("NOTIFY_TRANSPORT", None)
        os.environ.pop("NOTIFY_URL", None)


class OperatorNotify(Managed):
    def test_operator_loop_alert(self) -> None:
        cookie = self.bootstrap()
        self.request(
            "/api/admin/settings",
            {
                "url": "",
                "refresh_seconds": 1800,
                "allow_private_mail": False,
                "notify_transport": "webhook",
                "notify_url": "https://hooks.example.com/owner",
                "notify_topic": "",
                "notify_token": "owner-token",
                "notify_events": {"loop_failed": True, "startup_error": False},
            },
            cookie,
        )
        capture = Capture()
        with mock.patch("urllib.request.urlopen", capture):
            notify.loop_failed("mailbox check")
            notify.startup_error("config unreadable")
        self.assertEqual(len(capture.calls), 1)
        self.assertEqual(json.loads(capture.calls[0][1])["event"], "loop_failed")
        self.assertNotIn(
            "owner-token", json.dumps(self.request("/api/admin/settings", cookie=cookie)[1])
        )
