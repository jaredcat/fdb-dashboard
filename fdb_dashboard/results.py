"""Upstream commands run for the dashboard, with results the web app can show."""

import re
from typing import Any

from fuck_data_brokers import (
    errors,
    formcheck,
    person,
    records,
    regions,
    registry,
    replies,
    roster,
    telecom,
    tracker,
)

from . import brokers, digest, mailbox, outbox

State = dict[str, Any]

NO_MAILBOX = (
    "No mailbox is set up for sending. Connect Gmail with connect-gmail, "
    "or save SMTP settings with setup --mail smtp --remember in f-ck_data_brokers. "
    "You can also send each email yourself from the Outbox."
)
REGIONAL = (
    "Where you live, most brokers are written to only when you give their full name. "
    "Brokers lists them, along with the self-service steps."
)
# Upstream's wording for its own command line, said in the dashboard's terms.
WORDING: tuple[tuple[str, str], ...] = (
    (r"It is on your send page\.", "It is in your Outbox."),
    (r"The request is back on your forms page\.", "The form is waiting for you again."),
    (
        r'It is on your forms page now: run "forms"\. If it asks for ID, you can decline with '
        r'"noid [^"]+"\. If it fails, run "formproblem [^"]+"\.',
        "The form is now under Needs action. If it asks for ID, choose Form demands ID. "
        "If it fails, choose Form problem.",
    ),
    (r'If the link fails, run "formproblem [^"]+"\.', "If the link fails, choose Form problem."),
    (r'Run "formproblem [^"]+ retry" to resume\.', "Choose Resume request to try again."),
    (r'Use "send" to send queued mail\.', "It is in your Outbox."),
    (r'See "chase" for where to complain\.', "Use Chase late brokers to see where to complain."),
    (
        r"Then teach me, so I read the next one myself: teach KIND .*",
        "Then use Teach a reply phrase so the next one is read automatically.",
    ),
    (r"so I left it off your forms page\.", "so it was not used."),
    (
        r'If you know it is theirs, run "checkform [^"]+" to see what it asks first\.',
        "Use it only if you know it is theirs.",
    ),
    (
        r'Run "send" once to answer; a scheduled run goes by that answer\.',
        "Use Send queued mail once to confirm.",
    ),
    (
        r"Nothing was sent: set FDB_SMTP_PASS .*",
        "Nothing was sent: no mailbox is set up for sending.",
    ),
    (
        r'New letters were not sent: run "send" once .*',
        "New letters were not sent. Use Send queued mail once to confirm.",
    ),
    (r'Run "send" again for the rest', "Use Send queued mail again for the rest"),
    (r' See "list"\.', ""),
    (
        r'Close the form and run "noid" with its reference\.',
        "Close the form and choose Form demands ID.",
    ),
    (
        r'To decline the extra details, run "formproblem [^"]+"\.',
        "To decline the extra details, choose Form problem.",
    ),
    (
        r'If it also fails for you, run "formproblem [^"]+"\.',
        "If it also fails for you, choose Form problem.",
    ),
    (
        r'Run "checkform [^"]+" again before sharing details\.',
        "Choose What will it ask? to check it again before sharing details.",
    ),
    (r' Run "send", or use your send page\.', " Find it in your Outbox."),
    (
        r"Give the corrected email address \(--email\), the corrected request page \(--page\), or both\.",
        "Give the corrected email address, the corrected request page, or both.",
    ),
)


def plain(text: object) -> str:
    words = str(text or "")
    if words == regions.TIP:
        return REGIONAL
    for pattern, replacement in WORDING:
        words = re.sub(pattern, replacement, words)
    return words


def _count(number: int, one: str, many: str = "") -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def _name(state: State, ref: str) -> str:
    request = state["requests"].get(ref)
    if not request:
        return ref
    broker = state["brokers"].get(request["broker"], {})
    return digest.clean(broker.get("name") or request["broker"])


def _item(title: str, text: str = "", link: str = "", label: str = "") -> dict[str, str]:
    return {
        "title": title,
        "text": plain(text),
        "link": digest.safe_url(link),
        "label": label,
    }


def _result(message: str, **parts: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "message": plain(message),
        "notes": [],
        "sections": [],
        "answer": None,
        "outbox": False,
        "forms": False,
    }
    result.update(parts)
    result["notes"] = [plain(note) for note in result["notes"] if note]
    result["sections"] = [s for s in result["sections"] if s["items"]]
    return result


def _section(title: str, items: list[dict[str, str]]) -> dict[str, Any]:
    return {"title": title, "items": items}


def _queued(state: State, ref: str) -> bool:
    return any(item["ref"] == ref for item in outbox.waiting(state))


def _avoided(state: State, match: str, forms: bool) -> str:
    want = match.strip().lower()
    if not want or not roster.apps_avoided(state) or regions.region(state["profile"]):
        return ""
    names = [
        b["name"]
        for key, b in sorted(state["brokers"].items(), key=lambda pair: pair[1]["name"].lower())
        if roster.is_app(key)
        and not b.get("same_as")
        and bool(b.get("email")) != forms
        and want in b["name"].lower()
    ]
    if not names:
        return ""
    return "Platforms are excluded, so nothing was written for " + ", ".join(names[:5]) + "."


def letters(
    state: State, limit: int, match: str, everything: bool, keys: set[str] | None = None
) -> dict[str, Any]:
    profile = person.need_profile(state)
    if not state["brokers"]:
        roster.load_brokers(state)
    made = tracker.prepare(state, limit, match, everything=everything, keys=keys)
    notes = [
        f'{name} is a phone company. It is written to only once you add your number with telecom "{name}" in f-ck_data_brokers.'
        for name in telecom.not_yours(state, match)
    ]
    regional = bool(regions.region(profile))
    if not made:
        notes.append(_avoided(state, match, False))
        if regional:
            notes.append(REGIONAL)
        waiting = len(records.forms_waiting(state))
        if waiting:
            notes.append(f"{_count(waiting, 'form')} waiting under Needs action.")
        return _result(
            "No new letters to write" + (" for this filter." if match else "."),
            notes=notes,
            forms=bool(waiting),
        )
    platforms = [r for r in made if roster.is_app(r["broker"])]
    if everything and platforms:
        notes.append(
            "These platform letters ask for your account to be closed and all of it deleted. Download your data first."
        )
    elif everything:
        notes.append("None of these is a platform, so the letters are ordinary deletion requests.")
    if regional:
        notes.append("Review both languages and the details included before sending.")
    elif profile.get("reply_only"):
        notes.append("Each letter lists your name, lookup addresses and any location you gave.")
    else:
        notes.append(
            "Each letter includes your name and email, plus any other email or location you gave."
        )
    if state.get("simplelogin"):
        notes.append("SimpleLogin is on. Send these from the Outbox with Send queued mail.")
    items: list[dict[str, str]] = []
    for request in made:
        broker = state["brokers"][request["broker"]]
        text = broker.get("email", "")
        link = ""
        if regional and broker.get("mode") == "named":
            text = f"{text}. {broker['instructions']['en']}"
            link = broker.get("rights_url", "")
        items.append(_item(_name(state, request["ref"]), text, link, "Provider page"))
    return _result(
        f"Wrote {_count(len(made), 'letter')}. Nothing has been sent.",
        notes=notes,
        sections=[_section("New letters", items)],
        outbox=True,
    )


def forms(state: State, limit: int, match: str, keys: set[str] | None = None) -> dict[str, Any]:
    profile = person.need_profile(state)
    want = match.strip().lower()
    manual = (
        [row for row in regions.manual(profile["place"], match) if regions.exact(row, want)]
        if want and keys is None
        else []
    )
    if manual:
        return _result(
            "This service only takes self-service requests.",
            sections=[
                _section(
                    "Self-service",
                    [
                        _item(
                            row["name"], row["instructions"]["en"], row["rights_url"], "Open page"
                        )
                        for row in manual
                    ],
                )
            ],
        )
    made = (
        tracker.prepare_forms(state, limit, match)
        if keys is None
        else tracker.prepare(state, limit, match, forms=True, keys=keys)
    )
    waiting = records.forms_waiting(state)
    if not waiting:
        return _result(
            "No form-only brokers" + (f' matching "{match}"' if match else "") + " are waiting.",
            notes=[
                _avoided(state, match, True),
                REGIONAL if regions.region(profile) else "",
            ],
        )
    shown = made or waiting
    items = [
        _item(
            _name(state, r["ref"]),
            "",
            formcheck.request_form(state, r),
            "Open broker form",
        )
        for r in shown
    ]
    message = (
        f"Prepared {_count(len(made), 'form')}."
        if made
        else f"No new forms to prepare. {_count(len(waiting), 'form')} already waiting."
    )
    return _result(
        message,
        notes=[
            "Fill in and submit each form yourself, then record that you submitted it. If a form demands ID, choose Form demands ID."
        ],
        sections=[_section("New forms" if made else "Waiting forms", items)],
        forms=True,
    )


def chase(state: State) -> dict[str, Any]:
    out = tracker.chase(state)
    reminders, complaints = out["reminders"], out["complaints"]
    if not reminders and not complaints:
        return _result("Nobody to chase today. Come back when brokers are late.")
    by_mail = [r for r in reminders if r.get("to")]
    by_form = [r for r in reminders if r.get("form")]
    parts: list[str] = []
    if reminders:
        parts.append(f"Wrote {_count(len(reminders), 'reminder')}.")
    if complaints:
        parts.append(f"{_count(len(complaints), 'complaint')} ready to file.")
    return _result(
        " ".join(parts) + " Nothing has been sent.",
        sections=[
            _section(
                "Reminders",
                [
                    _item(r["broker"], "Waiting in the Outbox.")
                    if r.get("to")
                    else _item(
                        r["broker"],
                        "Submit this reminder on their form.",
                        r["form"],
                        "Open broker form",
                    )
                    for r in reminders
                ],
            ),
            _section(
                "Complaints",
                [
                    _item(
                        c["broker"],
                        f"The broker {c['why']}. Complain to {c['regulator']}. {c['how']} Include: {c['include']}",
                    )
                    for c in complaints
                ],
            ),
        ],
        outbox=bool(by_mail),
        forms=bool(by_form),
    )


def _sent(state: State, done: list[str]) -> list[dict[str, Any]]:
    sent: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    for line in done:
        ref, _, rest = line.partition(" ")
        if tracker.REFUSED in line:
            reason = line.split(tracker.REFUSED, 1)[1].removesuffix(")")
            failed.append(_item(_name(state, ref), "Refused by your mail server: " + reason))
        elif rest.startswith("(bounced"):
            failed.append(_item(_name(state, ref), "Bounced" + rest[len("(bounced") : -1]))
        else:
            label = records.mail_label(rest.strip("()")) if rest else "First letter"
            sent.append(_item(_name(state, ref), label[:1].upper() + label[1:]))
    return [_section("Sent", sent), _section("Not delivered", failed)]


def send(state: State, limit: int) -> dict[str, Any]:
    profile = person.need_profile(state)
    allow_new = not tracker.needs_letters_warning(state)
    done: list[str] = []
    if tracker.send_queue(state, limit, allow_new):
        if not mailbox.ready_to_send(profile):
            return _result(NO_MAILBOX, outbox=True, ok=False)
        done = tracker.send_all(state, limit, interactive=False, first_letters=allow_new)
    sections = _sent(state, done)
    count = len(sections[0]["items"])
    held = sorted(set(tracker.held(state).values()))
    notes = [
        "Held back for you to check: " + ", ".join(held) + ". Review these addresses in the Outbox."
        if held
        else ""
    ]
    message = f"Sent {_count(count, 'email')}." if done else "No email is waiting to be sent."
    return _result(
        message,
        notes=notes,
        sections=sections,
        outbox=bool(outbox.waiting(state)),
    )


def routine(state: State, limit: int, send_mail: bool) -> dict[str, Any]:
    done = tracker.routine(state, limit, send=send_mail, read=False)
    counts = [
        ("New brokers", done.get("new_brokers", 0)),
        ("Letters written", done.get("letters_written", 0)),
        ("Reminders written", done.get("reminders_written", 0)),
        ("Complaints ready", done.get("complaints_ready", 0)),
        ("Waiting in the Outbox", done.get("waiting_to_send", 0)),
        ("Forms waiting", done.get("forms_waiting", 0)),
    ]
    return _result(
        "Routine finished.",
        notes=list(done.get("notes", [])),
        sections=[
            _section("Summary", [_item(title, str(number)) for title, number in counts]),
            *_sent(state, list(done.get("sent", []))),
        ],
        outbox=bool(done.get("waiting_to_send")),
        forms=bool(done.get("forms_waiting")),
    )


def _answered(state: State, found: dict[str, Any]) -> dict[str, Any]:
    ref = found["ref"]
    answer = found.get("answer")
    queued = _queued(state, ref)
    request = state["requests"][ref]
    form = found.get("form") or ""
    if not form and records.form_waiting(request):
        form = formcheck.request_form(state, request)
    notes: list[str] = []
    if found.get("their_ref"):
        notes.append(f"Broker reference: {found['their_ref']}")
    return _result(
        f"{digest.clean(found['broker'])}: {found['meaning']}",
        notes=notes,
        sections=[
            _section(
                "Broker form",
                [_item(_name(state, ref), "", form, "Open broker form")] if form else [],
            )
        ],
        answer={
            "to": answer.get("to", ""),
            "subject": answer.get("subject", ""),
            "body": answer["body"],
            "queued": bool(answer.get("to")) and queued,
        }
        if answer
        else None,
        outbox=queued,
        forms=bool(form),
    )


def matches(state: State, text: str) -> list[dict[str, str]]:
    """Requests a reply without a reference may answer, likeliest first."""
    likely = replies.maybe_refs(state, text)
    if not likely:
        likely = [
            r["ref"]
            for r in sorted(state["requests"].values(), key=lambda r: -(r.get("sent_at") or 0))
            if r.get("sent_at")
        ]
    words = tracker.request_states(state)
    return [
        {"ref": ref, "label": f"{_name(state, ref)} · {ref} · {words.get(ref, '')}"}
        for ref in likely
    ]


def reply(state: State, ref: str, text: str) -> dict[str, Any]:
    if "\0" in text:
        raise errors.Oops("That reply is not text.")
    return _answered(state, replies.read_reply(state, ref, text))


def noid(state: State, ref: str) -> dict[str, Any]:
    return _answered(state, tracker.form_demands_id(state, ref))


def formproblem(state: State, ref: str, reason: str) -> dict[str, Any]:
    return _answered(state, tracker.form_problem(state, ref, reason))


def more(state: State) -> dict[str, Any]:
    steps = person.more(state)
    if not steps:
        return _result("Nothing has been checked for where you live yet.")
    return _result(
        "Other free ways to remove your details.",
        sections=[_section("Steps", [_item("", step) for step in steps])],
    )


def broker_write(state: State, key: str, everything: bool) -> dict[str, Any]:
    broker = brokers.find(state, key)
    name = str(broker["name"])
    asked = {form: tracker.asked_keys(state, form) for form in (False, True)}
    route = brokers.route(state, key, broker, asked)
    if not route:
        raise errors.Oops(
            f"Nothing new can be written to {digest.clean(name)} now. It may already have a request, or its category may be turned off."
        )
    if route == "form":
        return forms(state, 1, name, {key})
    return letters(state, 1, name, everything and roster.is_app(key), {key})


def refresh_brokers(state: State) -> dict[str, Any]:
    done = roster.load_brokers(state)
    notes = [f"{done['with_email']} of them take letters by email."]
    if done["dropped"]:
        notes.append(
            f"{_count(done['dropped'], 'broker')} left the list. Earlier requests are kept."
        )
    if not regions.region(state["profile"]):
        notes.append(registry.REGISTRY_CREDIT.replace("\n", " "))
    return _result(
        f"The list now has {_count(done['in_registry'], 'broker')}, {done['new']} of them new.",
        notes=notes,
    )


REQUIRED = {"yes": "Required", "sometimes": "Sometimes required", "no": "Optional"}


def checkform(state: State, ref: str, url: str) -> dict[str, Any]:
    done = formcheck.form_check(state, ref, url.strip())
    request = state["requests"][done["ref"]]
    fields: list[dict[str, str]] = []
    for field in done["fields"]:
        asks = field["asks"]
        what = (
            "Your letter already gives this"
            if asks in formcheck.LETTER_GIVES
            else f"Asks for {asks}"
            if asks
            else ""
        )
        level = REQUIRED.get(field["required"], "")
        fields.append(
            _item(
                digest.clean(field["label"] or field["type"]),
                " · ".join(part for part in (level, what) if part),
            )
        )
    notes: list[str] = []
    if done["url"] != formcheck.request_form(state, request):
        notes.append(
            "This is not the form on record for this request, so your details stay hidden. Check the recorded form to bring them back."
        )
    page = _item(digest.clean(done["broker"]), "", done["url"], "Open page")
    return _result(
        done["meaning"],
        notes=notes,
        sections=[_section("Page checked", [page]), _section("Fields on the form", fields)],
    )
