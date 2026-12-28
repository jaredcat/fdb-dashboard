"""The broker list, who on it gets letters, and help for filling in their forms."""

from collections.abc import Callable
from typing import Any

from fuck_data_brokers import (
    addresses,
    coverage,
    errors,
    person,
    regions,
    roster,
    storage,
    telecom,
    tracker,
)

from . import core, digest, outbox
from .core import Unavailable

State = dict[str, Any]
LIMIT = 100
QUERY_LIMIT = 200

STATUS = {
    "not asked yet": "Not asked yet",
    "already asked": "Already asked",
    "letter written, not sent": "Letter waiting",
    "form sheet written, not submitted": "Form waiting",
    "skipped by you": "Skipped",
    "off the list, no further requests": "Off the list",
    'sells work contacts; written to only after "business on"': "Work contacts",
    "platform (app-*); excluded while app emails are off": "Platform excluded",
    "platform (app-*); written to only when named with --match": "Platform",
    'not on a registry; written to only by its full name, or after "registered off"': "Not on a registry",
    "phone company (tel-*); written to only once it is yours: telecom NAME": "Not asked yet",
    "choose by full name, even with business on": "Only when chosen",
    "use optout-all or choose by full name, even with business on": "Only when chosen",
    "choose by full name or run business on": "Work contacts",
}

POLICIES: dict[str, Callable[[State, bool | None], dict[str, Any]]] = {
    "business": roster.business,
    "registered": roster.registered,
    "avoid_apps": roster.app_policy,
}
POLICY_STATE = {
    "business": "written_to",
    "registered": "registered_only",
    "avoid_apps": "avoid_apps",
}


def _url(value: object) -> str:
    return digest.safe_url(addresses.web_address(value))


def _guidance(profile: State, broker: State) -> str:
    language = "zh-Hans" if profile.get("place") == "china" else "zh-Hant"
    words: dict[str, str] = broker.get("instructions") or {}
    return " ".join(str(words.get(k, "")) for k in ("en", language)).strip()


def _broker_guidance(profile: State, broker: State) -> str:
    if not broker.get("regional"):
        return ""
    guidance = _guidance(profile, broker)
    if regions.number_email(broker):
        name = broker.get("alias", broker["name"])
        guidance += f' This service needs your own number. Use letters --match "{name}" --my-number in f-ck_data_brokers.'
    return guidance


def route(state: State, key: str, broker: State, asked: dict[bool, set[str]]) -> str:
    """What can be written to this one broker now: a letter, a form sheet, or nothing."""
    if key in state.get("skip", ()) or regions.number_email(broker):
        return ""
    forms = not broker.get("email")
    if key in asked[forms]:
        return ""
    want = str(broker["name"]).strip().lower()
    if not tracker.eligible_first(state, key, broker, want, forms):
        return ""
    return "form" if forms else "letter"


def _discarded(state: State, policy: str, on: bool) -> int:
    trial = {**state, "requests": dict(state["requests"])}
    POLICIES[policy](trial, on)
    return len(state["requests"]) - len(trial["requests"])


def _policy(state: State, policy: str) -> dict[str, Any]:
    now = POLICIES[policy](state, None)
    on = bool(now[POLICY_STATE[policy]])
    count = {"business": "companies", "registered": "registered", "avoid_apps": "platforms"}
    return {
        "id": policy,
        "on": on,
        "count": now[count[policy]],
        "discarded": _discarded(state, policy, not on),
    }


def listing(state: State, text: str = "") -> dict[str, Any]:
    profile = person.need_profile(state)
    regional = bool(regions.region(profile))
    want = text.strip().lower()
    found = roster.find_brokers(state, text, limit=LIMIT)
    ordered = sorted(regions.available(state).items(), key=lambda pair: pair[1]["name"].lower())
    keys = [key for key, broker in ordered if regions.contains(broker, want)][:LIMIT]
    asked = {forms: tracker.asked_keys(state, forms) for forms in (False, True)}
    skipped = set(state.get("skip", ()))
    fixed = state.get("fixed", {})
    brokers: list[dict[str, Any]] = []
    for key, row in zip(keys, found["brokers"], strict=True):
        broker = state["brokers"][key]
        status = STATUS.get(row["status"], row["status"])
        if telecom.is_tel(key) and not telecom.tel_ok(state, key) and key not in skipped:
            status = "Not your phone company"
        kind = row.get("type", "")
        brokers.append(
            {
                "key": key,
                "name": digest.clean(row["name"]),
                "match": row["name"],
                "email": row["email"],
                "website": _url(row["website"]),
                "form": _url(addresses.form_url(broker)),
                "source": digest.clean(row["from"]),
                "type": "" if kind in ("", "unsorted") else kind.replace("-", " ").capitalize(),
                "registered": bool(row["registered"]),
                "status": status,
                "skipped": key in skipped,
                "fixed": bool(fixed.get(key)),
                "platform": roster.is_app(key),
                "write": route(state, key, broker, asked),
                "guidance": _broker_guidance(profile, broker),
                "requests": [r["ref"] for r in row["requests"]],
            }
        )
    platforms: list[dict[str, Any]] = []
    if not regional:
        app_keys = [key for key, _ in ordered if roster.is_app(key)]
        for key, app in zip(app_keys, roster.apps(state), strict=True):
            platforms.append(
                {
                    "key": key,
                    "name": digest.clean(app["name"]),
                    "privacy": _url(app["their_privacy_page"]),
                    "download": _url(app["download_your_data_first"]),
                    "delete": _url(app["close_your_account_yourself"]),
                    "write": route(state, key, state["brokers"][key], asked),
                }
            )
    return {
        "total": len(ordered),
        "matching": found["matching"],
        "brokers": brokers,
        "regional": regional,
        "policies": [
            _policy(state, policy) for policy in (("business",) if regional else POLICIES)
        ],
        "platforms": platforms,
        "self_service": [
            {
                "name": digest.clean(row["name"]),
                "guidance": _guidance(profile, row),
                "link": _url(row.get("rights_url")),
            }
            for row in found.get("self_service", [])
        ],
    }


def get(text: str = "") -> dict[str, Any]:
    if len(text) > QUERY_LIMIT:
        raise Unavailable("That search is too long.", 400)
    with core.person():
        state = storage.load()
        if not state.get("profile"):
            raise Unavailable("This profile has not been set up.", 404)
        return listing(state, text)


def find(state: State, key: str) -> State:
    broker = regions.available(state).get(key)
    if not broker:
        raise errors.Oops("That broker is no longer on the list.")
    return broker


def skip(state: State, key: str, undo: bool) -> str:
    name = digest.clean(find(state, key)["name"])
    outbox.skip(state, key, undo)
    return ("No longer skipping " if undo else "Skipping ") + name + "."


def set_policy(state: State, policy: str, on: bool) -> str:
    if policy not in POLICIES:
        raise errors.Oops("Unknown setting.")
    if regions.region(state["profile"]) and policy != "business":
        raise errors.Oops("That setting is not used where you live.")
    before = len(state["requests"])
    POLICIES[policy](state, on)
    removed = before - len(state["requests"])
    words = {
        ("business", True): "Sellers of work contacts now get letters.",
        ("business", False): "Sellers of work contacts no longer get letters.",
        ("registered", True): "Only brokers on a government registry now get letters.",
        ("registered", False): "Every broker on the list can now get letters.",
        ("avoid_apps", True): "Platforms are now excluded.",
        ("avoid_apps", False): "Platforms you choose can now get letters.",
    }[(policy, on)]
    if removed:
        words += f" Discarded {removed} unsent draft{'s' * (removed != 1)}."
    return words


def _profile_fields(state: State, key: str, broker: State, profile: State) -> list[dict[str, str]]:
    fields = [{"label": "Copy name", "value": profile["name"]}]
    for number, address in enumerate(person.lookup_emails(profile)):
        fields.append({"label": "Copy other email" if number else "Copy email", "value": address})
    if not broker.get("regional"):
        for name, label in (
            ("city", "Copy city"),
            ("region", "Copy region"),
            ("country", "Copy country"),
        ):
            if profile.get(name):
                fields.append({"label": label, "value": profile[name]})
    phone: str = telecom.with_phone(state, key, profile).get("phone", "")
    if phone and telecom.is_tel(key):
        fields.append({"label": "Copy phone", "value": phone})
    return fields


def form_help(state: State, request: State, withheld: bool) -> dict[str, Any]:
    """What to paste into a broker's form, as upstream's forms page offers it."""
    profile = person.need_profile(state)
    key = request["broker"]
    broker = state["brokers"][key]
    regional = bool(broker.get("regional"))
    help_: dict[str, Any] = {"guidance": [], "source": "", "fields": [], "alternate": not regional}
    if withheld:
        return help_
    guidance: list[str] = help_["guidance"]
    source = ""
    if broker.get("regional"):
        guidance.append(_guidance(profile, broker))
        source = _url(broker.get("contact_source"))
    elif coverage.instructions(key):
        guidance.append(coverage.instructions(key))
    needs = telecom.form_needs(key)
    if needs:
        guidance.append(f"It needs: {needs}.")
    fields: list[dict[str, str]] = help_["fields"]
    if regions.private_form(broker, key):
        guidance.append(
            "Only paste text if the site has a request box. Enter your own contact or device details on the official page."
        )
    else:
        fields.extend(_profile_fields(state, key, broker, profile))
    if request.get("body"):
        fields.append({"label": "Copy request text", "value": request["body"]})
    help_["source"] = source
    return help_
