"""Checks of the structured command results."""

import time
from collections.abc import Callable
from typing import Any
from unittest import mock

from fuck_data_brokers import errors, roster, storage, tracker
from test_dashboard import Base

from fdb_dashboard import core, writes
from fdb_dashboard.core import Unavailable

HARBOR = "req-00000004"
FORM = "req-00000001"


class Results(Base):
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

    def run_command(self, command: str, **args: object) -> dict[str, Any]:
        return writes.run({"command": command, "args": args, "confirm": True})

    def test_letters(self) -> None:
        self.run_command("add_broker", name="Example Broker", email="privacy@example.org")
        result = self.run_command("letters", match="Example Broker")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["message"], "Wrote 1 letter. Nothing has been sent.")
        self.assertTrue(result["result"]["outbox"])
        self.assertEqual(result["result"]["sections"][0]["items"][0]["text"], "privacy@example.org")
        again = self.run_command("letters", match="Example Broker")
        self.assertEqual(again["message"], "No new letters to write for this filter.")

    def test_everything_needs_a_name(self) -> None:
        with self.assertRaises(Unavailable):
            self.run_command("letters", everything=True)
        with mock.patch.object(tracker, "prepare", return_value=[]) as prepare:
            self.run_command("letters", match="Example", everything=True)
        self.assertIs(prepare.call_args.kwargs["everything"], True)

    def test_forms(self) -> None:
        result = self.run_command("forms", match="Northstar Records")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["result"]["forms"])
        item = result["result"]["sections"][0]["items"][0]
        self.assertEqual(item["title"], "Northstar Records")
        self.assertTrue(item["link"].startswith("https://"))

    def test_forms_load_missing_brokers(self) -> None:
        def empty(state: dict[str, Any]) -> None:
            state.update(brokers={}, requests={}, mail=[])

        def load(state: dict[str, Any]) -> dict[str, Any]:
            state["brokers"]["ca-1"] = {
                "name": "Quarry Finder",
                "email": "",
                "website": "https://quarry.example.com",
                "rights_url": "https://quarry.example.com/privacy",
                "source": "Demo registry",
            }
            return {}

        self.change(empty)
        with mock.patch.object(roster, "load_brokers", side_effect=errors.Oops("Offline.")):
            failed = self.run_command("forms")
        self.assertFalse(failed["ok"], failed)
        self.assertIn("Offline.", failed["message"])
        with mock.patch.object(roster, "load_brokers", side_effect=load) as loaded:
            result = self.run_command("forms")
            self.run_command("forms")
        loaded.assert_called_once()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["result"]["sections"][0]["items"][0]["title"], "Quarry Finder")

    def test_chase(self) -> None:
        self.assertIn("Nobody to chase", self.run_command("chase")["message"])

        def late(state: dict[str, Any]) -> None:
            state["requests"][HARBOR]["due_at"] = time.time() - 86400

        self.change(late)
        result = self.run_command("chase")
        self.assertTrue(result["result"]["outbox"], result)
        self.assertEqual(result["result"]["sections"][0]["title"], "Reminders")

    def test_routine(self) -> None:
        with mock.patch.object(roster, "load_brokers", return_value={"new": 2}):
            result = self.run_command("routine")
        self.assertTrue(result["ok"], result)
        summary = result["result"]["sections"][0]["items"]
        self.assertEqual((summary[0]["title"], summary[0]["text"]), ("New brokers", "2"))
        self.assertTrue(result["result"]["outbox"])

    def test_reply_finds_reference(self) -> None:
        result = self.run_command("reply", text=f"Re: {HARBOR}\nWe refuse to delete your data.")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["message"].startswith("Harbor Lookup:"))

    def test_reply_offers_matches(self) -> None:
        text = "From: privacy@broker4.example.com\nWe have received your request."
        result = self.run_command("reply", text=text)
        self.assertFalse(result["ok"])
        self.assertEqual(result["matches"][0]["ref"], HARBOR)
        chosen = self.run_command("reply", ref=HARBOR, text=text)
        self.assertTrue(chosen["ok"], chosen)
        fallback = self.run_command("reply", text="Hello there.")
        self.assertGreater(len(fallback["matches"]), 1)

    def test_reply_answer_and_wording(self) -> None:
        result = self.run_command(
            "reply", ref=HARBOR, text="Please upload a copy of your government-issued photo ID."
        )
        answer = result["result"]["answer"]
        self.assertIsNotNone(answer, result)
        self.assertTrue(answer["queued"])
        self.assertTrue(result["result"]["outbox"])
        unclear = self.run_command("reply", ref="req-00000005", text="Bananas are yellow.")
        self.assertNotIn("teach KIND", unclear["message"])

    def test_reply_limit(self) -> None:
        with self.assertRaises(Unavailable):
            self.run_command("reply", ref=HARBOR, text="x" * (writes.REPLY_LIMIT + 1))

    def test_form_actions(self) -> None:
        result = self.run_command("formproblem", ref=FORM, reason="broken")
        self.assertTrue(result["ok"], result)
        self.assertIn("Resume request", result["message"])
        self.assertTrue(self.run_command("formproblem", ref=FORM, reason="retry")["ok"])
        result = self.run_command("noid", ref=FORM)
        self.assertTrue(result["ok"], result)
        self.assertNotIn("send page", result["message"])

    def test_more(self) -> None:
        result = self.run_command("more")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["result"]["sections"][0]["items"])
        self.assertEqual(result["result"]["sections"][0]["title"], "")
