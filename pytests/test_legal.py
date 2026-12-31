"""Checks of the public privacy and terms pages and their contact details."""

import json
import os
from typing import Any

from test_admin import PEOPLE, Managed
from test_dashboard import Base

LEGAL = "/api/legal"
SETTINGS = "/api/admin/settings"
NAME = "FDB_DASHBOARD_OPERATOR_NAME"
EMAIL = "FDB_DASHBOARD_CONTACT_EMAIL"
BLANK: dict[str, Any] = {"operator_name": "", "contact_email": "", "taken": []}


def settings(**changes: object) -> dict[str, Any]:
    return {
        "url": "",
        "refresh_seconds": 1800,
        "allow_private_mail": False,
        "notify_transport": "",
        "notify_url": "",
        "notify_topic": "",
        "notify_token": "",
        "notify_events": {"loop_failed": True, "startup_error": True},
        **changes,
    }


class Public(Base):
    def setUp(self) -> None:
        super().setUp()
        os.environ.pop(NAME, None)
        os.environ.pop(EMAIL, None)

    def test_open_before_sign_in(self) -> None:
        self.start()
        for path in ("/privacy", "/terms"):
            self.assertEqual(self.request(path)[:2], (200, b"<title>app</title>"))
        self.assertEqual(self.request(LEGAL)[:2], (200, BLANK))
        self.assertEqual(self.request(LEGAL, {})[0], 401)

    def test_environment_without_config_directory(self) -> None:
        os.environ.update({NAME: " Example Org ", EMAIL: "help@example.com"})
        self.start()
        self.assertEqual(
            self.request(LEGAL)[1],
            {"operator_name": "Example Org", "contact_email": "help@example.com", "taken": []},
        )

    def test_existing_person_keeps_address(self) -> None:
        os.environ["FDB_DASHBOARD_PEOPLE"] = json.dumps({"privacy": self.people["john"]})
        self.start()
        self.assertEqual(self.request(LEGAL)[1]["taken"], ["privacy"])
        self.assertEqual(self.request("/privacy")[0], 200)


class Contact(Managed):
    def setUp(self) -> None:
        super().setUp()
        os.environ.pop(NAME, None)
        os.environ.pop(EMAIL, None)
        self.cookie = self.bootstrap()

    def post(self, **changes: object) -> tuple[int, Any]:
        return self.request(SETTINGS, settings(**changes), self.cookie)[:2]

    def test_save_keep_and_clear(self) -> None:
        shown = self.request(SETTINGS, cookie=self.cookie)[1]
        self.assertEqual(shown["operator_name"], {"value": "", "managed": False})
        self.assertEqual(shown["contact_email"], {"value": "", "managed": False})

        status, saved = self.post(operator_name=" Robin ", contact_email="robin@example.com")
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["operator_name"]["value"], "Robin")
        expected: dict[str, Any] = {
            "operator_name": "Robin",
            "contact_email": "robin@example.com",
            "taken": [],
        }
        self.assertEqual(self.request(LEGAL)[1], expected)

        self.assertEqual(self.post()[0], 200)
        self.assertEqual(self.request(LEGAL)[1], expected)

        self.assertEqual(self.post(operator_name="", contact_email="")[0], 200)
        self.assertEqual(self.request(LEGAL)[1], BLANK)

    def test_invalid_values(self) -> None:
        for address in ("robin", "robin@example", "a@b.c, d@e.f", "a@b.c?cc=d", "a b@c.d"):
            status, body = self.post(contact_email=address)
            self.assertEqual(status, 400, address)
            self.assertIn("email address", body["error"])
        self.assertEqual(self.post(operator_name="x" * 201)[0], 400)
        self.assertEqual(self.post(operator_name=7)[0], 400)
        self.assertEqual(self.request(LEGAL)[1], BLANK)

    def test_environment_wins(self) -> None:
        self.assertEqual(
            self.post(operator_name="Saved", contact_email="saved@example.com")[0], 200
        )
        os.environ.update({NAME: "From env", EMAIL: "env@example.com"})
        shown = self.request(SETTINGS, cookie=self.cookie)[1]
        self.assertEqual(shown["operator_name"], {"value": "From env", "managed": True})
        self.assertEqual(self.request(LEGAL)[1]["contact_email"], "env@example.com")
        self.assertEqual(self.post(operator_name="Other")[0], 409)
        self.assertEqual(
            self.post(operator_name="From env", contact_email="env@example.com")[0], 200
        )
        self.assertEqual(self.post()[0], 200)
        del os.environ[NAME]
        self.assertEqual(self.request(LEGAL)[1]["operator_name"], "Saved")

    def test_new_people_cannot_take_pages(self) -> None:
        for slug in ("privacy", "terms"):
            status, body = self.create(self.cookie, slug)
            self.assertEqual(status, 400)
            self.assertIn("uses that address", body["error"])
        self.assertEqual(self.request(PEOPLE, cookie=self.cookie)[1]["people"], [])
