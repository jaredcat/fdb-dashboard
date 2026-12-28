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


def _argument(key: str, kind: type, default: Any, value: Any) -> Any:
    valid = type(value) is kind
    if valid and kind is list:
        items = cast("list[object]", value)
        valid = bool(items) and all(isinstance(i, str) and i.strip() for i in items)
    elif valid and default is None:
        valid = bool(value.strip())
    if not valid:
        raise Unavailable(f"A valid {key} is required.", 400)
    return value


def _arguments(name: str, given: object) -> dict[str, Any]:
    if name not in COMMANDS or not isinstance(given, dict):
        raise Unavailable("Unknown action.", 400)
    spec = COMMANDS[name]
    values = cast("dict[str, Any]", given)
    if set(values) - set(spec):
        raise Unavailable.invalid()
    result = {
        key: _argument(key, kind, default, values.get(key, default))
        for key, (kind, default) in spec.items()
    }
    if "limit" in result and not 1 <= result["limit"] <= 100:
        raise Unavailable("The limit must be between 1 and 100.", 400)
    if name == "letters" and result["everything"] and not result["match"].strip():
        raise Unavailable("Name the platform to ask for everything, account included.", 400)
    if name == "reply" and len(result["text"]) > REPLY_LIMIT:
        raise Unavailable("The reply is too long. Paste up to 100,000 characters.", 400)
    return result


def _outbox_sent(state: dict[str, Any], args: dict[str, Any]) -> str:
    done = outbox.mark_sent(state, args["ids"])
    return f"Recorded {len(done)} email{'s' * (len(done) != 1)} as sent."


def _their_ref(state: dict[str, Any], args: dict[str, Any]) -> str:
    tracker.set_their_ref(state, args["ref"], args["number"])
    return "Saved the broker's reference."


def _skip_broker(state: dict[str, Any], args: dict[str, Any]) -> str:
    request = state["requests"].get(args["ref"])
    if not request:
        raise errors.Oops("That request is no longer on record.")
    broker = state["brokers"].get(request["broker"], {}).get("name", request["broker"])
    outbox.skip(state, request["broker"], args["undo"])
    return ("No longer skipping " if args["undo"] else "Skipping ") + broker + "."


def _add_broker(state: dict[str, Any], args: dict[str, Any]) -> str:
    roster.add_broker(state, args["name"], args["email"], args["website"])
    return "Broker added."


def _teach(state: dict[str, Any], args: dict[str, Any]) -> str:
    replies.teach(state, args["kind"], args["phrase"])
    return "Learned."


# Commands whose outcome is printed. A returned message is printed for them.
PRINTED: dict[str, Callable[[dict[str, Any], dict[str, Any]], object]] = {
    "sent": lambda s, a: tracker.record_sent(s, [a["ref"]]) or "Recorded.",
    "outbox_sent": _outbox_sent,
    "outbox_leave": lambda s, a: outbox.leave_out(s, a["id"]),
    "their_ref": _their_ref,
    "skip_broker": _skip_broker,
    "broker_skip": lambda s, a: brokers.skip(s, a["key"], a["undo"]),
    "broker_policy": lambda s, a: brokers.set_policy(s, a["policy"], a["on"]),
    "add_broker": _add_broker,
    "teach": _teach,
}


def _call(name: str, state: dict[str, Any], args: dict[str, Any]) -> None:
    if name in PRINTED:
        print(PRINTED[name](state, args))
    elif name == "skip":
        commands.do_skip(state, args["text"], args["undo"])
    elif name == "fix":
        commands.do_fix(
            state, args["text"], args["email"] or None, args["page"] or None, args["undo"]
        )


def _check_demo(name: str, args: dict[str, Any]) -> None:
    if not demo.active():
        return
    if name == "send" or args.get("send"):
        raise Unavailable("The demo never sends email.", 400)
    if name in ("refresh_brokers", "checkform"):
        raise Unavailable("The demo never downloads the broker list or reads broker forms.", 400)


def _needs_warning(name: str, state: dict[str, Any], args: dict[str, Any]) -> bool:
    writes_letters = (
        name in ("letters", "send")
        or args.get("send")
        or (name == "broker_write" and state["brokers"].get(args["key"], {}).get("email"))
    )
    return (
        bool(writes_letters)
        and not args.get("accept_warning")
        and tracker.needs_letters_warning(state)
    )


def _unmatched_reply(state: dict[str, Any], text: str) -> dict[str, Any]:
    choices = results.matches(state, text)
    if not choices:
        return {
            "ok": False,
            "message": "There are no sent requests to match this reply to.",
        }
    likely = bool(replies.maybe_refs(state, text))
    return {
        "ok": False,
        "message": "Which request is this reply about?"
        if likely
        else "No matching request was found. Choose the request this reply is about.",
        "matches": choices,
    }


def run(body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("command"))
    args = _arguments(name, body.get("args", {}))
    if body.get("confirm") is not True:
        raise Unavailable("Confirm this action first.", 400)
    _check_demo(name, args)
    output = io.StringIO()
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            raise Unavailable("This profile has not been set up.", 404)
        if _needs_warning(name, state, args):
            return {"ok": False, "warning": tracker.LETTERS_WARNING, "message": ""}
        if (
            name == "reply"
            and not args["ref"].strip()
            and not replies.find_ref(state, args["text"])
        ):
            return _unmatched_reply(state, args["text"])
        if not demo.active():
            roster.keep_current(state)
        found: dict[str, Any] = {}

        def work() -> None:
            if args.get("accept_warning"):
                tracker.accept_letters_warning(state)
            if name in STRUCTURED:
                found.update(STRUCTURED[name](state, args))
            else:
                _call(name, state, args)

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
