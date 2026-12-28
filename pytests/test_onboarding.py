"""Checks of profile setup and editing."""

import json
import os
from pathlib import Path
from typing import Any
from unittest import mock

from fuck_data_brokers import errors, laws, mailsettings, person, roster, storage
from test_dashboard import Base

from fdb_dashboard import core, onboarding
from fdb_dashboard.core import Unavailable

NEW = {
    "name": "Robin Example",
    "email": "robin.privacy@example.com",
    "email2": "robin@example.com",
    "reply_only": True,
    "city": "Oakland",
    "region": "California",
    "country": "US",
    "place": "california",
    "setup": True,
    "accept_policy": True,
}


class Onboarding(Base):
    def setUp(self) -> None:
        super().setUp()
        self.root = Path(self.people["john"]["home"]).parent
        self.home = self.root / "robin"
        self.people["robin"] = {"name": "Robin", "home": str(self.home), "users": ["admin"]}
        os.environ["FDB_DASHBOARD_PEOPLE"] = json.dumps(self.people)

    def save(self, **changes: object) -> dict[str, Any]:
        current = onboarding.get()["profile"]
        return onboarding.save(onboarding.check({**current, **changes}))

    def state(self) -> dict[str, Any]:
        with core.person():
            return storage.load()

    def test_new_person(self) -> None:
        self.start()
        path = "/api/people/robin/profile"
        self.assertEqual(self.request(path)[0], 401)
        admin = self.login()
        self.assertEqual(self.request("/api/people/sam/profile", cookie=admin)[0], 404)
        self.assertEqual(self.request("/api/people/sam/profile", NEW, cookie=admin)[0], 404)
        self.assertEqual(self.request(path, NEW, cookie=admin, csrf=False)[0], 403)

        status, body, _ = self.request(path, cookie=admin)
        self.assertEqual(status, 200)
        self.assertFalse(body["configured"])
        self.assertEqual({p["id"] for p in body["places"]}, set(laws.PLACES))
        self.assertFalse(self.home.exists())

        refused = {**NEW, "accept_policy": False}
        self.assertEqual(self.request(path, refused, cookie=admin)[0], 400)
        invalid = {**NEW, "email": "nope"}
        self.assertEqual(self.request(path, invalid, cookie=admin)[0], 400)
        self.assertFalse(self.home.exists())

        def load(state: dict[str, Any]) -> dict[str, Any]:
            state["brokers"]["b"] = {"name": "Broker", "email": "p@broker.example"}
            return {}

        with (
            mock.patch.dict(os.environ, {"FDB_DASHBOARD_DEMO": "0"}),
            mock.patch.object(roster, "load_brokers", side_effect=load) as loaded,
        ):
            status, body, _ = self.request(path, NEW, cookie=admin)
        self.assertEqual(status, 200, body)
        loaded.assert_called_once()
        self.assertTrue(body["configured"])
        self.assertIn(person.DROP_TIP, body["notes"])
        self.assertIn("1 broker is on your list.", body["notes"])
        with core.person(self.home):
            state = storage.load()
        self.assertTrue(state["profile"]["reply_only"])
        self.assertIn("b", state["brokers"])
        self.assertTrue(self.request("/api/people/robin", cookie=admin)[1]["configured"])
        self.assertEqual(self.request(path, NEW, cookie=admin)[0], 409)

    def test_existing_directory(self) -> None:
        self.home.mkdir(mode=0o700)
        with core.person(self.home):
            with self.assertRaises(Unavailable):
                onboarding.save(onboarding.check({**NEW, "accept_policy": False}))
            with (
                mock.patch.dict(os.environ, {"FDB_DASHBOARD_DEMO": "0"}),
                mock.patch.object(roster, "load_brokers", side_effect=errors.Oops("offline")),
            ):
                result = onboarding.save(onboarding.check(NEW))
            self.assertIn("Refresh list", " ".join(result["notes"]))
            self.assertEqual(storage.load()["profile"]["name"], "Robin Example")

    def test_edit(self) -> None:
        with core.person():
            state = storage.load()
            state["profile"]["alias_domain"] = "optout.example.com"
            storage.save(state)
        with mock.patch.object(roster, "load_brokers") as loaded:
            result = self.save(name="Johnny Example")
        loaded.assert_not_called()
        self.assertEqual(result["message"], "Profile saved.")
        self.assertGreater(result["rewritten"], 0)
        state = self.state()
        self.assertEqual(state["profile"]["alias_domain"], "optout.example.com")
        self.assertEqual(result["alias_domain"], "optout.example.com")
        self.assertIn("Johnny Example", state["requests"]["req-0000000b"]["body"])

    def test_invalid(self) -> None:
        for changes in (
            {"place": "mars"},
            {"name": "x" * 201},
            {"reply_only": "yes"},
            {"alias_domain": "example.com"},
            {"reply_only": True, "email2": ""},
            {"country": "China"},
        ):
            with self.subTest(changes=changes), self.assertRaises(Unavailable):
                self.save(**changes)
        self.assertEqual(self.state()["profile"]["name"], "John Example")
        with self.assertRaisesRegex(Unavailable, "Where you live"):
            self.save(country="China")

    def test_connected_mailbox_keeps_email(self) -> None:
        self.assertFalse(onboarding.get()["email_locked"])
        with core.person():
            mailsettings.save(
                {"email": "john@example.com", "transport": "gmail", "client_id": "client"}
            )
        self.assertTrue(onboarding.get()["email_locked"])
        with self.assertRaises(Unavailable) as caught:
            self.save(email="other@example.com")
        self.assertEqual(caught.exception.status, 409)
        self.save(email="JOHN@example.com", city="Fresno")
        profile = self.state()["profile"]
        self.assertEqual((profile["email"], profile["city"]), ("john@example.com", "Fresno"))

    def test_regional(self) -> None:
        result = self.save(place="china", country="China", city="", region="")
        self.assertTrue(any("full name" in note for note in result["notes"]))
        with (
            mock.patch.dict(os.environ, {"FDB_DASHBOARD_DEMO": "0"}),
            mock.patch.object(roster, "load_brokers") as loaded,
        ):
            self.save(place="uk", country="UK")
        loaded.assert_called_once()
