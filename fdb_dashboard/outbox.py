"""Mail waiting to go out, and the exact changes the dashboard makes to it."""

from typing import Any

from fuck_data_brokers import errors, person, records, tracker

from . import i18n


def item_id(item: dict[str, Any]) -> str:
    """A first letter is named by its reference, a follow-up by reference and label."""
    return item["ref"] if item["label"] == "request" else f"{item['ref']}:{item['label']}"


def waiting(state: dict[str, Any]) -> list[dict[str, Any]]:
    skipped = set(state.get("skip", ()))
    return [
        item
        for item in records.unsent(state)
        if state["requests"][item["ref"]]["broker"] not in skipped
    ]


def _kind(label: str) -> str:
    if label == "request":
        return i18n.t("outbox.first")
    words = records.mail_label(label.removeprefix("answer-"))
    if label.startswith("answer-"):
        return i18n.t("outbox.answer", label=words)
    return words[:1].upper() + words[1:]


def listing(state: dict[str, Any]) -> list[dict[str, Any]]:
    profile = person.need_profile(state)
    held = tracker.held(state)
    result: list[dict[str, Any]] = []
    for item in waiting(state):
        request = state["requests"][item["ref"]]
        broker = state["brokers"][request["broker"]]
        sender = person.for_broker(profile, broker)["email"]
        result.append(
            {
                "id": item_id(item),
                "ref": item["ref"],
                "label": item["label"],
                "kind": _kind(item["label"]),
                "broker": " ".join(str(item["broker"]).split()),
                "to": item["to"],
                "sender": sender,
                "subject": item["subject"],
                "body": item["body"],
                "held": item["ref"] in held,
                "refused": bool(request.get("send_refused")),
            }
        )
    return result


def _find(state: dict[str, Any], ids: list[str]) -> list[dict[str, Any]]:
    found = {item_id(item): item for item in waiting(state)}
    missing = [name for name in ids if name not in found]
    if missing:
        raise errors.Oops(i18n.t("outbox.missing", ids=", ".join(missing)))
    return [found[name] for name in dict.fromkeys(ids)]


def mark_sent(state: dict[str, Any], ids: list[str]) -> list[str]:
    """Record exactly these emails as sent."""
    items = _find(state, ids)
    done: list[str] = []
    for item in items:
        ref, label = item["ref"], item["label"]
        if label != "request":
            done += records.clear_mail(
                state, lambda m, ref=ref, label=label: m["ref"] == ref and m["label"] == label
            )
            continue
        # A bare reference would also take any follow-up queued under it.
        others = [m for m in state.get("mail", []) if m["ref"] == ref]
        state["mail"] = [m for m in state.get("mail", []) if m["ref"] != ref]
        try:
            tracker.record_sent(state, [ref])
        finally:
            state["mail"] = [*state.get("mail", []), *others]
        done.append(ref)
    return done


def leave_out(state: dict[str, Any], name: str) -> str:
    item = _find(state, [name])[0]
    ref, label = item["ref"], item["label"]
    if label != "request":
        records.clear_mail(state, lambda m: m["ref"] == ref and m["label"] == label, sent=False)
        return i18n.t("outbox.set_aside", kind=_kind(label).lower(), name=item["broker"])
    skip(state, state["requests"][ref]["broker"])
    return i18n.t("outbox.skipping", name=item["broker"])


def skip(state: dict[str, Any], key: str, undo: bool = False) -> None:
    """Skip one broker by its key, as roster.skip_brokers does for every name match."""
    if key not in state["brokers"]:
        raise errors.Oops(i18n.t("brokers.gone"))
    skipped = set(state.get("skip", []))
    skipped = skipped - {key} if undo else skipped | {key}
    state["skip"] = sorted(skipped)
    if undo:
        return
    unsent: list[str] = []
    for ref, request in state["requests"].items():
        if request["broker"] != key or request["state"] != "draft":
            continue
        if not request["sent_at"]:
            unsent.append(ref)
        elif request.get("via") != "form":
            # Upstream still sends a redrafted letter of a skipped broker.
            request["state"] = "sent"
            records.log(request, "Letter to the new address set aside, not sent.")
    for ref in unsent:
        del state["requests"][ref]
    records.clear_mail(
        state,
        lambda m: m["ref"] in state["requests"] and state["requests"][m["ref"]]["broker"] == key,
        sent=False,
    )
