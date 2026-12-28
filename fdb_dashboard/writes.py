"""Actions that change things, each one an upstream command the person confirmed."""

import contextlib
import io
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

from fuck_data_brokers import commands, errors, person, replies, roster, storage, tracker

from . import core, demo, mailbox, outbox
from .core import Unavailable

# name: {argument: (type, default)}; a default of None means required.
COMMANDS: dict[str, dict[str, tuple[type, Any]]] = {
    "letters": {"limit": (int, 20), "match": (str, ""), "accept_warning": (bool, False)},
    "send": {"limit": (int, 20), "accept_warning": (bool, False)},
    "forms": {"limit": (int, 5), "match": (str, "")},
    "chase": {},
    "routine": {"limit": (int, 20), "send": (bool, False)},
    "reply": {"ref": (str, None), "text": (str, None)},
    "sent": {"ref": (str, None)},
    "outbox_sent": {"ids": (list, None)},
    "outbox_leave": {"id": (str, None)},
    "their_ref": {"ref": (str, None), "number": (str, None)},
    "skip_broker": {"ref": (str, None), "undo": (bool, False)},
    "noid": {"ref": (str, None)},
    "formproblem": {"ref": (str, None), "reason": (str, None)},
    "skip": {"text": (str, None), "undo": (bool, False)},
    "add_broker": {"name": (str, None), "email": (str, ""), "website": (str, "")},
    "fix": {"text": (str, None), "email": (str, ""), "page": (str, ""), "undo": (bool, False)},
    "teach": {"kind": (str, None), "phrase": (str, None)},
    "more": {},
}
MAILS = ("send", "routine")


def _arguments(name: str, given: object) -> dict[str, Any]:
    if name not in COMMANDS or not isinstance(given, dict):
        raise Unavailable("Unknown action.", 400)
    spec = COMMANDS[name]
    values = cast("dict[str, Any]", given)
    if set(values) - set(spec):
        raise Unavailable("Invalid request.", 400)
    result: dict[str, Any] = {}
    for key, (kind, default) in spec.items():
        value = values.get(key, default)
        if type(value) is not kind:
            raise Unavailable(f"A valid {key} is required.", 400)
        if kind is list:
            items = cast("list[object]", value)
            if not items or not all(isinstance(i, str) and i.strip() for i in items):
                raise Unavailable(f"A valid {key} is required.", 400)
        elif default is None and not value.strip():
            raise Unavailable(f"A valid {key} is required.", 400)
        result[key] = value
    if "limit" in result and not 1 <= result["limit"] <= 100:
        raise Unavailable("The limit must be between 1 and 100.", 400)
    return result


def _send(state: dict[str, Any], limit: int) -> None:
    profile = person.need_profile(state)
    allow_new = not tracker.needs_letters_warning(state)
    if tracker.send_queue(state, limit, allow_new):
        if not mailbox.ready_to_send(profile):
            raise errors.Oops(
                "No mailbox is set up for sending. Connect Gmail with connect-gmail, "
                "or save SMTP settings with setup --mail smtp --remember in f-ck_data_brokers."
            )
        done = tracker.send_all(state, limit, interactive=False, first_letters=allow_new)
        refused = [line for line in done if tracker.REFUSED in line]
        sent = [line for line in done if line not in refused]
        if refused:
            print("Not sent: " + ", ".join(refused))
        if sent:
            print("Sent: " + ", ".join(sent))
    else:
        print("No email is waiting to be sent.")
    held = tracker.held(state)
    if held:
        print("Not sent: " + ", ".join(sorted(set(held.values()))) + ". " + tracker.HELD)


def _call(name: str, state: dict[str, Any], args: dict[str, Any]) -> object:
    if args.get("accept_warning"):
        tracker.accept_letters_warning(state)
    if name == "letters":
        commands.do_letters(state, args["limit"], args["match"])
    elif name == "send":
        _send(state, args["limit"])
    elif name == "forms":
        commands.do_forms(state, args["limit"], args["match"])
    elif name == "chase":
        commands.do_chase(state)
    elif name == "routine":
        done = tracker.routine(state, args["limit"], send=args["send"], read=False)
        for key, value in done.items():
            if value and not key.endswith("_page"):
                print(f"{key.replace('_', ' ')}: {value}")
    elif name == "reply":
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".txt", dir=storage.home(), delete=False
        ) as file:
            file.write(args["text"])
        try:
            commands.do_reply(state, args["ref"], file.name)
        finally:
            Path(file.name).unlink()
    elif name == "sent":
        print(tracker.record_sent(state, [args["ref"]]) or "Recorded.")
    elif name == "outbox_sent":
        done = outbox.mark_sent(state, args["ids"])
        print(f"Recorded {len(done)} email{'s' * (len(done) != 1)} as sent.")
    elif name == "outbox_leave":
        print(outbox.leave_out(state, args["id"]))
    elif name == "their_ref":
        tracker.set_their_ref(state, args["ref"], args["number"])
        print("Saved the broker's reference.")
    elif name == "skip_broker":
        request = state["requests"].get(args["ref"])
        if not request:
            raise errors.Oops("That request is no longer on record.")
        broker = state["brokers"].get(request["broker"], {}).get("name", request["broker"])
        outbox.skip(state, request["broker"], args["undo"])
        print(("No longer skipping " if args["undo"] else "Skipping ") + broker + ".")
    elif name == "noid":
        commands.do_noid(state, args["ref"])
    elif name == "formproblem":
        commands.do_form_problem(state, args["ref"], args["reason"])
    elif name == "skip":
        commands.do_skip(state, args["text"], args["undo"])
    elif name == "add_broker":
        roster.add_broker(state, args["name"], args["email"], args["website"])
        print("Broker added.")
    elif name == "fix":
        commands.do_fix(
            state, args["text"], args["email"] or None, args["page"] or None, args["undo"]
        )
    elif name == "teach":
        replies.teach(state, args["kind"], args["phrase"])
        print("Learned.")
    elif name == "more":
        commands.do_more(state)


def run(body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("command"))
    args = _arguments(name, body.get("args", {}))
    if body.get("confirm") is not True:
        raise Unavailable("Confirm this action first.", 400)
    if demo.active() and (name == "send" or args.get("send")):
        raise Unavailable("The demo never sends email.", 400)
    output = io.StringIO()
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            raise Unavailable("This profile has not been set up.", 404)
        if (
            (name in ("letters", "send") or args.get("send"))
            and not args.get("accept_warning")
            and tracker.needs_letters_warning(state)
        ):
            return {"ok": False, "warning": tracker.LETTERS_WARNING, "message": ""}
        roster.keep_current(state)
        stdin = sys.stdin
        sys.stdin = io.StringIO("")  # upstream must never wait for a person here
        try:
            with contextlib.redirect_stdout(output):
                code = commands.attempt(lambda: _call(name, state, args))
        finally:
            sys.stdin = stdin
        storage.save(state)
    return {"ok": code == 0, "message": output.getvalue().strip() or "Done."}
