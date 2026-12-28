"""Checks of the outbox and the request actions."""

import unittest
from typing import Any
from unittest import mock

from fuck_data_brokers import roster, storage
from test_dashboard import Base

from fdb_dashboard import core, model, writes

FIRST = "req-0000000b"
FOLLOW = "req-0000000c:reminder"


class Outbox(Base):
    def setUp(self) -> None:
        super().setUp()
        patch = mock.patch.object(roster, "keep_current")
        patch.start()
        self.addCleanup(patch.stop)

    def run_command(self, name: str, **args: object) -> dict[str, Any]:
        return writes.run({"command": name, "args": args, "confirm": True})

    def request_of(self, ref: str) -> dict[str, Any]:
        return next(r for r in model.get()["requests"] if r["ref"] == ref)

    def ids(self) -> list[str]:
        return [item["id"] for item in model.get()["outbox"]]

    def test_listing(self) -> None:
        view = model.get()
        first, follow = view["outbox"]
        self.assertEqual((first["id"], first["kind"]), (FIRST, "First letter"))
        self.assertEqual((follow["id"], follow["kind"]), (FOLLOW, "Reminder"))
        self.assertEqual(first["to"], "privacy@broker11.example.com")
        self.assertEqual(first["sender"], "john@example.com")
        self.assertTrue(view["manual_mail"])
        with core.person():
            state = storage.load()
            state["profile"]["alias_domain"] = "optout.example.com"
            state["simplelogin"] = "auto"
            state["requests"][FIRST]["send_refused"] = True
            state["brokers"]["demo-12"]["unseen"] = True
            storage.save(state)
        view = model.get()
        first, follow = view["outbox"]
        self.assertEqual(first["sender"], "larkspur-listings@optout.example.com")
        self.assertTrue(first["refused"])
        self.assertTrue(follow["held"])
        self.assertFalse(view["manual_mail"])

    def test_mark_only_the_given_emails(self) -> None:
        with core.person():
            state = storage.load()
            state["mail"].append(
                {"ref": FIRST, "label": "answer-refused", "subject": "S", "body": "B"}
            )
            storage.save(state)
        result = self.run_command("outbox_sent", ids=[FIRST, FOLLOW])
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.ids(), [FIRST + ":answer-refused"])
        self.assertEqual(self.request_of(FIRST)["status"], "sent")

    def test_stale_email_changes_nothing(self) -> None:
        result = self.run_command("outbox_sent", ids=[FIRST, "req-00000004:reminder"])
        self.assertFalse(result["ok"])
        self.assertEqual(self.ids(), [FIRST, FOLLOW])
        for bad in ([], [1], "all"):
            with self.assertRaises(core.Unavailable):
                self.run_command("outbox_sent", ids=bad)

    def test_leave_out(self) -> None:
        self.assertTrue(self.run_command("outbox_leave", id=FOLLOW)["ok"])
        self.assertEqual(self.ids(), [FIRST])
        self.assertFalse(self.request_of("req-0000000c")["skipped"])
        self.assertTrue(self.run_command("outbox_leave", id=FIRST)["ok"])
        self.assertEqual(self.ids(), [])
        with core.person():
            self.assertEqual(storage.load()["skip"], ["demo-11"])

    def test_skip_one_broker(self) -> None:
        with core.person():
            state = storage.load()
            state["brokers"]["demo-99"] = {"name": "Tidewater Trace Plus", "email": "a@b.example"}
            storage.save(state)
        self.assertTrue(self.run_command("skip_broker", ref="req-0000000c")["ok"])
        request = self.request_of("req-0000000c")
        self.assertTrue(request["skipped"])
        self.assertEqual(request["category"], "dismissed")
        self.assertEqual(self.ids(), [FIRST])
        with core.person():
            self.assertEqual(storage.load()["skip"], ["demo-12"])
        self.assertTrue(self.run_command("skip_broker", ref="req-0000000c", undo=True)["ok"])
        self.assertFalse(self.request_of("req-0000000c")["skipped"])

    def test_skip_redrafted_letter(self) -> None:
        with core.person():
            state = storage.load()
            state["requests"]["req-00000004"]["state"] = "draft"
            storage.save(state)
        self.assertIn("req-00000004", self.ids())
        self.assertTrue(self.run_command("outbox_leave", id="req-00000004")["ok"])
        with core.person():
            state = storage.load()
        self.assertEqual(state["requests"]["req-00000004"]["state"], "sent")

    def test_their_ref(self) -> None:
        self.assertEqual(self.request_of("req-00000005")["their_ref"], "MA-48213")
        result = self.run_command("their_ref", ref="req-00000004", number="HL-1")
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.request_of("req-00000004")["their_ref"], "HL-1")

    def test_request_commands(self) -> None:
        form = self.request_of("req-00000001")["commands"]
        self.assertTrue(form["noid"])
        self.assertFalse(form["submit"])
        self.assertEqual(form["formproblem"], ["broken", "details"])
        self.assertEqual(self.request_of(FIRST)["commands"]["sent"], FIRST)
        self.assertEqual(self.request_of("req-0000000c")["commands"]["sent"], FOLLOW)
        plain = self.request_of("req-00000004")["commands"]
        self.assertEqual(plain, {"sent": "", "submit": False, "noid": False, "formproblem": []})
        self.assertEqual(
            self.request_of("req-00000003")["commands"]["formproblem"], ["broken", "details"]
        )
        with core.person():
            state = storage.load()
            state["requests"]["req-00000001"].update(state="form_blocked", form_previous="draft")
            storage.save(state)
        self.assertEqual(self.request_of("req-00000001")["commands"]["formproblem"], ["retry"])


if __name__ == "__main__":
    unittest.main()
