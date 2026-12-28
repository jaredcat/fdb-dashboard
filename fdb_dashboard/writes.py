"""Actions that change things, each one an upstream command the person confirmed."""

import contextlib
import io
import sys
from collections.abc import Callable
from typing import Any, cast

from fuck_data_brokers import commands, errors, replies, roster, storage, tracker

from . import brokers, core, demo, outbox, results
from .core import Unavailable

# name: {argument: (type, default)}; a default of None means required.
COMMANDS: dict[str, dict[str, tuple[type, Any]]] = {
    "letters": {
        "limit": (int, 20),
        "match": (str, ""),
        "everything": (bool, False),
        "accept_warning": (bool, False),
    },
    "send": {"limit": (int, 20), "accept_warning": (bool, False)},
    "forms": {"limit": (int, 5), "match": (str, "")},
    "chase": {},
    "routine": {"limit": (int, 20), "send": (bool, False)},
    "reply": {"ref": (str, ""), "text": (str, None)},
    "sent": {"ref": (str, None)},
    "outbox_sent": {"ids": (list, None)},
    "outbox_leave": {"id": (str, None)},
    "their_ref": {"ref": (str, None), "number": (str, None)},
    "skip_broker": {"ref": (str, None), "undo": (bool, False)},
    "broker_write": {
        "key": (str, None),
        "everything": (bool, False),
        "accept_warning": (bool, False),
    },
    "broker_skip": {"key": (str, None), "undo": (bool, False)},
    "broker_policy": {"policy": (str, None), "on": (bool, False)},
    "refresh_brokers": {},
    "checkform": {"ref": (str, None), "url": (str, "")},
    "noid": {"ref": (str, None)},
    "formproblem": {"ref": (str, None), "reason": (str, None)},
    "skip": {"text": (str, None), "undo": (bool, False)},
    "add_broker": {"name": (str, None), "email": (str, ""), "website": (str, "")},
    "fix": {"text": (str, None), "email": (str, ""), "page": (str, ""), "undo": (bool, False)},
    "teach": {"kind": (str, None), "phrase": (str, None)},
    "more": {},
}
MAILS = ("send", "routine")
REPLY_LIMIT = 100_000
STRUCTURED: dict[str, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]] = {
    "letters": lambda s, a: results.letters(s, a["limit"], a["match"], a["everything"]),
    "send": lambda s, a: results.send(s, a["limit"]),
    "forms": lambda s, a: results.forms(s, a["limit"], a["match"]),
    "chase": lambda s, _: results.chase(s),
    "routine": lambda s, a: results.routine(s, a["limit"], a["send"]),
    "reply": lambda s, a: results.reply(s, a["ref"].strip(), a["text"]),
    "noid": lambda s, a: results.noid(s, a["ref"]),
    "formproblem": lambda s, a: results.formproblem(s, a["ref"], a["reason"]),
    "more": lambda s, _: results.more(s),
    "broker_write": lambda s, a: results.broker_write(s, a["key"], a["everything"]),
    "refresh_brokers": lambda s, _: results.refresh_brokers(s),
    "checkform": lambda s, a: results.checkform(s, a["ref"], a["url"]),
}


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
    if name == "letters" and result["everything"] and not result["match"].strip():
        raise Unavailable("Name the platform to ask for everything, account included.", 400)
    if name == "reply" and len(result["text"]) > REPLY_LIMIT:
        raise Unavailable("The reply is too long. Paste up to 100,000 characters.", 400)
    return result


def _call(name: str, state: dict[str, Any], args: dict[str, Any]) -> object:
    if name == "sent":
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
    elif name == "broker_skip":
        print(brokers.skip(state, args["key"], args["undo"]))
    elif name == "broker_policy":
        print(brokers.set_policy(state, args["policy"], args["on"]))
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


def run(body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("command"))
    args = _arguments(name, body.get("args", {}))
    if body.get("confirm") is not True:
        raise Unavailable("Confirm this action first.", 400)
    if demo.active() and (name == "send" or args.get("send")):
        raise Unavailable("The demo never sends email.", 400)
    if demo.active() and name in ("refresh_brokers", "checkform"):
        raise Unavailable("The demo never downloads the broker list or reads broker forms.", 400)
    output = io.StringIO()
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            raise Unavailable("This profile has not been set up.", 404)
        if (
            (
                name in ("letters", "send")
                or args.get("send")
                or (name == "broker_write" and state["brokers"].get(args["key"], {}).get("email"))
            )
            and not args.get("accept_warning")
            and tracker.needs_letters_warning(state)
        ):
            return {"ok": False, "warning": tracker.LETTERS_WARNING, "message": ""}
        if (
            name == "reply"
            and not args["ref"].strip()
            and not replies.find_ref(state, args["text"])
        ):
            choices = results.matches(state, args["text"])
            if not choices:
                return {
                    "ok": False,
                    "message": "There are no sent requests to match this reply to.",
                }
            likely = bool(replies.maybe_refs(state, args["text"]))
            return {
                "ok": False,
                "message": "Which request is this reply about?"
                if likely
                else "No matching request was found. Choose the request this reply is about.",
                "matches": choices,
            }
        if not demo.active():
            roster.keep_current(state)
        found: dict[str, Any] = {}

        def work() -> object:
            if args.get("accept_warning"):
                tracker.accept_letters_warning(state)
            if name in STRUCTURED:
                found.update(STRUCTURED[name](state, args))
                return None
            return _call(name, state, args)

        stdin = sys.stdin
        sys.stdin = io.StringIO("")  # upstream must never wait for a person here
        try:
            with contextlib.redirect_stdout(output):
                code = commands.attempt(work)
        finally:
            sys.stdin = stdin
        storage.save(state)
    if found:
        ok = found.pop("ok", True)
        return {"ok": ok, "message": found.pop("message"), "result": found}
    return {"ok": code == 0, "message": results.plain(output.getvalue().strip()) or "Done."}
