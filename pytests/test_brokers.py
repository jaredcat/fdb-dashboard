"""Checks of the broker list and form help."""

import os
from collections.abc import Callable
from typing import Any
from unittest import mock

from fuck_data_brokers import coverage, formcheck, roster, storage, tracker
from test_dashboard import Base

from fdb_dashboard import brokers, core, model, writes
from fdb_dashboard.core import Unavailable

FORM = "req-00000001"
PAGE = """<form action="/privacy">
<label for="n">Full name</label><input id="n" name="name" required>
<label for="e">Email</label><input id="e" name="email" type="email" required>
<label for="d">Date of birth</label><input id="d" name="dob" required>
<button>Submit privacy request</button></form>"""


class Brokers(Base):
    def setUp(self) -> None:
        super().setUp()
        patch = mock.patch.object(roster, "keep_current")
        patch.start()
        self.addCleanup(patch.stop)
        self.change(tracker.accept_letters_warning)

    def change(self, edit: Callable[[dict[str, Any]], None]) -> None:
        with core.person():
            state = storage.load()
            edit(state)
            storage.save(state)

    def state(self) -> dict[str, Any]:
        with core.person():
            return storage.load()

    def run_command(self, command: str, **args: object) -> dict[str, Any]:
        return writes.run({"command": command, "args": args, "confirm": True})

    def live(self, command: str, **args: object) -> dict[str, Any]:
        with mock.patch.dict(os.environ, {"FDB_DASHBOARD_DEMO": "0"}):
            return self.run_command(command, **args)

    def row(self, key: str) -> dict[str, Any]:
        return next(b for b in brokers.get()["brokers"] if b["key"] == key)

    def policy(self, name: str) -> dict[str, Any]:
        return next(p for p in brokers.get()["policies"] if p["id"] == name)

    def help(self, ref: str = FORM) -> Any:
        return next(r for r in model.get()["requests"] if r["ref"] == ref)["form_help"]

    def test_endpoint(self) -> None:
        self.start()
        self.assertEqual(self.request("/api/people/john/brokers")[0], 401)
        admin = self.login()
        self.assertEqual(self.request("/api/people/sam/brokers", cookie=admin)[0], 404)
        status, body, _ = self.request("/api/people/john/brokers?q=meadow%20pro", cookie=admin)
        self.assertEqual(status, 200)
        self.assertEqual([b["key"] for b in body["brokers"]], ["demo-13"])
        long = "/api/people/john/brokers?q=" + "a" * (brokers.QUERY_LIMIT + 1)
        self.assertEqual(self.request(long, cookie=admin)[0], 400)

    def test_listing(self) -> None:
        found = brokers.get()
        state = self.state()
        for row in found["brokers"]:
            self.assertEqual(row["name"], state["brokers"][row["key"]]["name"])
        self.assertEqual(self.row("demo-13")["write"], "letter")
        self.assertEqual(self.row("demo-14")["write"], "form")
        self.assertEqual(self.row("demo-4")["write"], "")
        self.assertEqual(self.row("demo-4")["status"], "Already asked")
        self.assertEqual(self.row("demo-15")["status"], "Work contacts")
        platform = found["platforms"][0]
        self.assertEqual(platform["key"], "app-demo")
        self.assertTrue(platform["download"].endswith("/download"))
        self.assertTrue(platform["delete"].endswith("/delete"))

    def test_limit(self) -> None:
        def many(state: dict[str, Any]) -> None:
            for n in range(120):
                state["brokers"][f"x-{n}"] = {"name": f"Extra {n:03}", "email": "a@b.example"}

        self.change(many)
        found = brokers.get("extra")
        self.assertEqual((found["matching"], len(found["brokers"])), (120, 100))
        self.assertEqual(found["brokers"][-1]["key"], "x-99")

    def test_write(self) -> None:
        self.change(
            lambda s: s["brokers"].update(
                {"demo-0": {"name": "Meadow Profiles Plus", "email": "p@b.example"}}
            )
        )
        result = self.run_command("broker_write", key="demo-13")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["result"]["outbox"])
        written = {r["broker"] for r in self.state()["requests"].values()}
        self.assertIn("demo-13", written)
        self.assertNotIn("demo-0", written)
        self.assertFalse(self.run_command("broker_write", key="demo-13")["ok"])
        form = self.run_command("broker_write", key="demo-14")
        self.assertTrue(form["result"]["forms"], form)
        platform = self.run_command("broker_write", key="app-demo", everything=True)
        self.assertTrue(platform["ok"], platform)
        self.assertIn("account", platform["result"]["notes"][0])

    def test_write_warning(self) -> None:
        with mock.patch.object(tracker, "needs_letters_warning", return_value=True):
            self.assertIn("warning", self.run_command("broker_write", key="demo-13"))
            self.assertTrue(self.run_command("broker_write", key="demo-14")["ok"])

    def test_skip(self) -> None:
        self.change(
            lambda s: s["brokers"].update(
                {"demo-0": {"name": "Larkspur Listings Plus", "email": "p@b.example"}}
            )
        )
        self.assertTrue(self.run_command("broker_skip", key="demo-11")["ok"])
        state = self.state()
        self.assertEqual(state["skip"], ["demo-11"])
        self.assertNotIn("req-0000000b", state["requests"])
        self.assertTrue(self.row("demo-11")["skipped"])
        self.assertEqual(self.row("demo-11")["write"], "")
        self.run_command("broker_skip", key="demo-11", undo=True)
        self.assertEqual(self.state()["skip"], [])
        self.assertFalse(self.run_command("broker_skip", key="missing")["ok"])

    def test_policies(self) -> None:
        before = set(self.state()["requests"])
        registered = self.policy("registered")
        self.assertFalse(registered["on"])
        self.assertEqual(registered["discarded"], 1)
        self.assertEqual(set(self.state()["requests"]), before)
        result = self.run_command("broker_policy", policy="registered", on=True)
        self.assertIn("Discarded 1 unsent draft.", result["message"])
        self.assertTrue(self.policy("registered")["on"])

        self.run_command("broker_policy", policy="business", on=True)
        self.run_command("broker_write", key="demo-15")
        self.assertEqual(self.policy("business")["discarded"], 1)
        self.run_command("broker_policy", policy="business", on=False)
        self.assertFalse(self.state()["business"])

        self.run_command("broker_write", key="app-demo")
        self.assertEqual(self.policy("avoid_apps")["discarded"], 1)
        self.run_command("broker_policy", policy="avoid_apps", on=True)
        self.assertEqual(brokers.get()["platforms"][0]["write"], "")
        self.assertFalse(self.run_command("broker_policy", policy="other", on=True)["ok"])

    def test_demo_stays_offline(self) -> None:
        with self.assertRaises(Unavailable):
            self.run_command("refresh_brokers")
        with self.assertRaises(Unavailable):
            self.run_command("checkform", ref=FORM)
        with mock.patch.object(roster, "keep_current") as keep:
            self.run_command("broker_skip", key="demo-13")
        keep.assert_not_called()

    def test_refresh(self) -> None:
        done = {"in_registry": 20, "new": 3, "with_email": 15, "dropped": 1, "from": "x"}
        with mock.patch.object(roster, "load_brokers", return_value=done):
            result = self.live("refresh_brokers")
        self.assertEqual(result["message"], "The list now has 20 brokers, 3 of them new.")

    def test_form_help(self) -> None:
        self.change(lambda s: s["profile"].update(email2="other@example.com"))
        labels = {f["label"]: f["value"] for f in self.help()["fields"]}
        self.assertEqual(labels["Copy name"], "John Example")
        self.assertEqual(labels["Copy email"], "john@example.com")
        self.assertEqual(labels["Copy other email"], "other@example.com")
        self.assertEqual(labels["Copy city"], "Sacramento")
        self.assertIn("Copy request text", labels)
        self.assertIsNotNone(self.help("req-00000002"))
        self.assertIsNone(self.help("req-00000004"))

    def test_private_and_phone_forms(self) -> None:
        with mock.patch.object(coverage, "instructions", return_value="Use their portal."):
            found = self.help()
        self.assertEqual(found["guidance"][0], "Use their portal.")
        self.assertEqual([f["label"] for f in found["fields"]], ["Copy request text"])

        def carrier(state: dict[str, Any]) -> None:
            state["brokers"]["tel-demo"] = state["brokers"]["demo-1"]
            state["requests"][FORM]["broker"] = "tel-demo"
            state["telecom"] = {"tel-demo": {"phone": "+15555550100"}}

        self.change(carrier)
        labels = {f["label"]: f["value"] for f in self.help()["fields"]}
        self.assertEqual(labels["Copy phone"], "+15555550100")

    def test_checkform(self) -> None:
        with mock.patch.object(formcheck, "read_page", return_value=PAGE) as read:
            result = self.live("checkform", ref=FORM)
            self.assertTrue(result["ok"], result)
            self.assertIn("choose Form problem", result["message"])
            fields = result["result"]["sections"][1]["items"]
            self.assertEqual(fields[0]["title"], "Full name")
            self.assertIn("already gives", fields[0]["text"])
            self.assertTrue(self.help()["fields"])

            other = self.live("checkform", ref=FORM, url="https://broker1.example.com/optout")
            self.assertEqual(read.call_args.args[0], "https://broker1.example.com/optout")
        self.assertTrue(other["result"]["notes"])
        self.assertEqual(self.help()["fields"], [])
        note = next(r for r in model.get()["requests"] if r["ref"] == FORM)["form_note"]
        self.assertIn("What will it ask?", note)

    def test_regional(self) -> None:
        def move(state: dict[str, Any]) -> None:
            state["profile"].update(place="china", country="China")
            state["requests"] = {}
            state["mail"] = []
            roster.load_brokers(state)

        self.change(move)
        found = brokers.get()
        self.assertTrue(found["regional"])
        self.assertEqual([p["id"] for p in found["policies"]], ["business"])
        self.assertEqual(found["platforms"], [])
        self.assertTrue(found["brokers"][0]["guidance"])
        self.assertFalse(self.run_command("broker_policy", policy="registered", on=True)["ok"])
        target = next(b for b in found["brokers"] if b["write"] == "form")
        result = self.run_command("broker_write", key=target["key"])
        self.assertTrue(result["ok"], result)
        ref = next(iter(self.state()["requests"]))
        found_help = self.help(ref)
        self.assertFalse(found_help["alternate"])
        self.assertTrue(found_help["source"])
