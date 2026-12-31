"""Upstream commands run for the dashboard, with results the web app can show."""

import re
from typing import Any, cast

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

from . import brokers, digest, i18n, mailbox, outbox

State = dict[str, Any]


def open_form() -> str:
    return i18n.t("result.open_form")


def no_mailbox() -> str:
    return i18n.t("result.no_mailbox")


def regional() -> str:
    return i18n.t("result.regional")


# Keep the old names for callers that still import them.
NO_MAILBOX = (
    "No mailbox is set up for sending. Connect one under Settings, "
    "or send each email yourself from the Outbox."
)
REGIONAL = (
    "Where you live, most brokers are written to only when you give their full name. "
    "Brokers lists them, along with the self-service steps."
)
OPEN_FORM = "Open broker form"

# Upstream's wording for its own command line, said in the dashboard's terms.
WORDING: tuple[tuple[str, str], ...] = (
    (r"It is on your send page\.", "result.outbox_wording"),
    (r"The request is back on your forms page\.", "result.form_waiting_again"),
    (
        r'It is on your forms page now: run "forms"\. If it asks for ID, you can decline with '
        r'"noid [^"]+"\. If it fails, run "formproblem [^"]+"\.',
        "result.form_needs_action",
    ),
    (r'If the link fails, run "formproblem [^"]+"\.', "result.link_fails"),
    (r'Run "formproblem [^"]+ retry" to resume\.', "result.resume"),
    (r'Use "send" to send queued mail\.', "result.outbox_wording"),
    (r'See "chase" for where to complain\.', "result.chase_hint"),
    (
        r"Then teach me, so I read the next one myself: teach KIND .*",
        "result.teach_hint",
    ),
    (r"so I left it off your forms page\.", "result.left_off"),
    (
        r'If you know it is theirs, run "checkform [^"]+" to see what it asks first\.',
        "result.use_if_theirs",
    ),
    (
        r'Run "send" once to answer; a scheduled run goes by that answer\.',
        "result.send_once",
    ),
    (
        r"Nothing was sent: set FDB_SMTP_PASS .*",
        "result.no_mailbox_send",
    ),
    (
        r'New letters were not sent: run "send" once .*',
        "result.letters_unsent",
    ),
    (r'Run "send" again for the rest', "result.send_rest"),
    (r' See "list"\.', ""),
    (
        r'Close the form and run "noid" with its reference\.',
        "result.close_noid",
    ),
    (
        r'To decline the extra details, run "formproblem [^"]+"\.',
        "result.decline_details",
    ),
    (
        r'If it also fails for you, run "formproblem [^"]+"\.',
        "result.also_fails",
    ),
    (
        r'Run "checkform [^"]+" again before sharing details\.',
        "result.check_again",
    ),
    (r' Run "send", or use your send page\.', "result.find_outbox"),
    (
        r"Give the corrected email address \(--email\), the corrected request page \(--page\), or both\.",
        "result.correct_contact",
    ),
)


def plain(text: object) -> str:
    words = str(text or "")
    if words == regions.TIP:
        return regional()
    for pattern, replacement in WORDING:
        words = re.sub(pattern, i18n.t(replacement) if replacement else "", words)
    return words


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
    return i18n.t("result.platforms_avoided", names=", ".join(names[:5]))


def _no_letters(state: State, match: str, is_regional: bool, notes: list[str]) -> dict[str, Any]:
    notes.append(_avoided(state, match, False))
    if is_regional:
        notes.append(regional())
    waiting = len(records.forms_waiting(state))
    if waiting:
        notes.append(i18n.t("result.forms_waiting", count=waiting))
    return _result(
        i18n.t("result.no_letters_filter" if match else "result.no_letters"),
        notes=notes,
        forms=bool(waiting),
    )


def _letter(state: State, request: dict[str, Any], is_regional: bool) -> dict[str, str]:
    broker = state["brokers"][request["broker"]]
    text = broker.get("email", "")
    link = ""
    if is_regional and broker.get("mode") == "named":
        text = f"{text}. {broker['instructions']['en']}"
        link = broker.get("rights_url", "")
    return _item(_name(state, request["ref"]), text, link, i18n.t("result.provider_page"))


def letters(
    state: State, limit: int, match: str, everything: bool, keys: set[str] | None = None
) -> dict[str, Any]:
    profile = person.need_profile(state)
    if not state["brokers"]:
        roster.load_brokers(state)
    made = tracker.prepare(state, limit, match, everything=everything, keys=keys)
    notes = [i18n.t("result.phone_company", name=name) for name in telecom.not_yours(state, match)]
    is_regional = bool(regions.region(profile))
    if not made:
        return _no_letters(state, match, is_regional, notes)
    if everything and any(roster.is_app(r["broker"]) for r in made):
        notes.append(i18n.t("result.close_accounts"))
    elif everything:
        notes.append(i18n.t("result.not_platform"))
    if is_regional:
        notes.append(i18n.t("result.review_languages"))
    elif profile.get("reply_only"):
        notes.append(i18n.t("result.reply_only_letter"))
    else:
        notes.append(i18n.t("result.full_letter"))
    if state.get("simplelogin"):
        notes.append(i18n.t("result.simplelogin"))
    return _result(
        i18n.t("result.wrote_letters", count=len(made)),
        notes=notes,
        sections=[
            _section(i18n.t("result.new_letters"), [_letter(state, r, is_regional) for r in made])
        ],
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
            i18n.t("result.self_only"),
            sections=[
                _section(
                    i18n.t("result.self_service"),
                    [
                        _item(
                            row["name"],
                            row["instructions"]["en"],
                            row["rights_url"],
                            i18n.t("result.open_page"),
                        )
                        for row in manual
                    ],
                )
            ],
        )
    if not state["brokers"]:
        roster.load_brokers(state)
    made = (
        tracker.prepare_forms(state, limit, match)
        if keys is None
        else tracker.prepare(state, limit, match, forms=True, keys=keys)
    )
    waiting = records.forms_waiting(state)
    if not waiting:
        return _result(
            i18n.t(
                "result.no_forms_match" if match else "result.no_forms",
                match=match,
            ),
            notes=[
                _avoided(state, match, True),
                regional() if regions.region(profile) else "",
            ],
        )
    shown = made or waiting
    items = [
        _item(
            _name(state, r["ref"]),
            "",
            formcheck.request_form(state, r),
            open_form(),
        )
        for r in shown
    ]
    message = (
        i18n.t("result.prepared_forms", count=len(made))
        if made
        else i18n.t("result.forms_already", count=len(waiting))
    )
    return _result(
        message,
        notes=[i18n.t("result.fill_forms")],
        sections=[_section(i18n.t("result.new_forms" if made else "result.waiting_forms"), items)],
        forms=True,
    )


def chase(state: State) -> dict[str, Any]:
    out = tracker.chase(state)
    reminders, complaints = out["reminders"], out["complaints"]
    if not reminders and not complaints:
        return _result(i18n.t("result.nobody_chase"))
    by_mail = [r for r in reminders if r.get("to")]
    by_form = [r for r in reminders if r.get("form")]
    parts: list[str] = []
    if reminders:
        parts.append(i18n.t("result.wrote_reminders", count=len(reminders)))
    if complaints:
        parts.append(i18n.t("result.complaints_ready", count=len(complaints)))
    return _result(
        " ".join(parts) + " " + i18n.t("result.nothing_sent"),
        sections=[
            _section(
                i18n.t("result.reminders"),
                [
                    _item(r["broker"], i18n.t("result.waiting_outbox"))
                    if r.get("to")
                    else _item(
                        r["broker"],
                        i18n.t("result.submit_reminder"),
                        r["form"],
                        open_form(),
                    )
                    for r in reminders
                ],
            ),
            _section(
                i18n.t("result.complaints"),
                [
                    _item(
                        c["broker"],
                        i18n.t(
                            "result.complaint_text",
                            why=c["why"],
                            regulator=c["regulator"],
                            how=c["how"],
                            include=c["include"],
                        ),
                    )
                    for c in complaints
                ],
            ),
        ],
        outbox=bool(by_mail),
        forms=bool(by_form),
    )


def _mail_kind(rest: str) -> str:
    if not rest:
        return i18n.t("outbox.first")
    label = records.mail_label(rest.strip("()"))
    return label[:1].upper() + label[1:]


def _sent(state: State, done: list[str]) -> list[dict[str, Any]]:
    sent: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    for line in done:
        ref, _, rest = line.partition(" ")
        if tracker.REFUSED in line:
            reason = line.split(tracker.REFUSED, 1)[1].removesuffix(")")
            failed.append(_item(_name(state, ref), i18n.t("result.refused_mail", reason=reason)))
        elif rest.startswith("(bounced"):
            failed.append(
                _item(
                    _name(state, ref), i18n.t("result.bounced", detail=rest[len("(bounced") : -1])
                )
            )
        else:
            sent.append(_item(_name(state, ref), _mail_kind(rest)))
    return [_section(i18n.t("result.sent"), sent), _section(i18n.t("result.not_delivered"), failed)]


def send(state: State, limit: int) -> dict[str, Any]:
    profile = person.need_profile(state)
    allow_new = not tracker.needs_letters_warning(state)
    done: list[str] = []
    if tracker.send_queue(state, limit, allow_new):
        if not mailbox.ready_to_send(profile):
            return _result(no_mailbox(), outbox=True, ok=False)
        done = tracker.send_all(state, limit, interactive=False, first_letters=allow_new)
    sections = _sent(state, done)
    count = len(sections[0]["items"])
    held = sorted(set(tracker.held(state).values()))
    notes = [i18n.t("result.held", names=", ".join(held)) if held else ""]
    message = i18n.t("result.sent_mail", count=count) if done else i18n.t("result.none_waiting")
    return _result(
        message,
        notes=notes,
        sections=sections,
        outbox=bool(outbox.waiting(state)),
    )


def routine(state: State, limit: int, send_mail: bool) -> dict[str, Any]:
    done = tracker.routine(state, limit, send=send_mail, read=False)
    counts = [
        (i18n.t("result.new_brokers"), done.get("new_brokers", 0)),
        (i18n.t("result.letters_written"), done.get("letters_written", 0)),
        (i18n.t("result.reminders_written"), done.get("reminders_written", 0)),
        (i18n.t("result.complaints_ready_label"), done.get("complaints_ready", 0)),
        (i18n.t("result.waiting_in_outbox"), done.get("waiting_to_send", 0)),
        (i18n.t("result.forms_waiting_label"), done.get("forms_waiting", 0)),
    ]
    return _result(
        i18n.t("result.routine_done"),
        notes=list(done.get("notes", [])),
        sections=[
            _section(
                i18n.t("result.summary"), [_item(title, str(number)) for title, number in counts]
            ),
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
        notes.append(i18n.t("result.broker_ref", ref=found["their_ref"]))
    return _result(
        f"{digest.clean(found['broker'])}: {found['meaning']}",
        notes=notes,
        sections=[
            _section(
                i18n.t("result.broker_form"),
                [_item(_name(state, ref), "", form, open_form())] if form else [],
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
        raise errors.Oops(i18n.t("result.reply_not_text"))
    return _answered(state, replies.read_reply(state, ref, text))


def noid(state: State, ref: str) -> dict[str, Any]:
    return _answered(state, tracker.form_demands_id(state, ref))


def formproblem(state: State, ref: str, reason: str) -> dict[str, Any]:
    return _answered(state, tracker.form_problem(state, ref, reason))


def more(state: State) -> dict[str, Any]:
    steps = person.more(state)
    if not steps:
        return _result(i18n.t("result.nothing_checked"))
    return _result(
        i18n.t("result.other_ways"),
        sections=[_section("", [_item("", step) for step in steps])],
    )


def broker_write(state: State, key: str, everything: bool) -> dict[str, Any]:
    broker = brokers.find(state, key)
    name = str(broker["name"])
    asked = {form: tracker.asked_keys(state, form) for form in (False, True)}
    route = brokers.route(state, key, broker, asked)
    if not route:
        raise errors.Oops(i18n.t("result.cannot_write", name=digest.clean(name)))
    if route == "form":
        return forms(state, 1, name, {key})
    return letters(state, 1, name, everything and roster.is_app(key), {key})


def refresh_brokers(state: State) -> dict[str, Any]:
    done = roster.load_brokers(state)
    notes = [i18n.t("result.take_letters", count=done["with_email"])]
    if done["dropped"]:
        notes.append(i18n.t("result.left_list", count=done["dropped"]))
    if not regions.region(state["profile"]):
        notes.append(cast(str, registry.REGISTRY_CREDIT).replace("\n", " "))
    return _result(
        i18n.t("result.list_now", count=done["in_registry"], new=done["new"]),
        notes=notes,
    )


def checkform(state: State, ref: str, url: str) -> dict[str, Any]:
    done = formcheck.form_check(state, ref, url.strip())
    request = state["requests"][done["ref"]]
    fields: list[dict[str, str]] = []
    for field in done["fields"]:
        asks = field["asks"]
        what = i18n.t("result.asks_for", field=asks) if asks else ""
        if asks in formcheck.LETTER_GIVES:
            what = i18n.t("result.already_gives")
        level = {
            "yes": i18n.t("result.required"),
            "sometimes": i18n.t("result.sometimes"),
            "no": i18n.t("result.optional"),
        }.get(field["required"], "")
        fields.append(
            _item(
                digest.clean(field["label"] or field["type"]),
                " · ".join(part for part in (level, what) if part),
            )
        )
    notes: list[str] = []
    if done["url"] != formcheck.request_form(state, request):
        notes.append(i18n.t("result.wrong_form"))
    page = _item(digest.clean(done["broker"]), "", done["url"], i18n.t("result.open_page"))
    return _result(
        done["meaning"],
        notes=notes,
        sections=[
            _section(i18n.t("result.page_checked"), [page]),
            _section(i18n.t("result.fields"), fields),
        ],
    )
