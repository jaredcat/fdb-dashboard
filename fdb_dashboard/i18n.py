"""Catalog lookup, Accept-Language negotiation, and a person's saved language."""

from __future__ import annotations

import contextlib
import datetime
import json
import re
from collections.abc import Callable, Generator
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Any, cast

from fuck_data_brokers import storage

from .core import Unavailable, write_private

DEFAULT = "en"
FILE = "prefs.json"
Catalog = dict[str, Any]
_LOCALE: ContextVar[str] = ContextVar("fdb_locale", default=DEFAULT)
_PLACEHOLDER = re.compile(r"\{([A-Za-z_]\w*)\}", re.ASCII)
_catalogs: dict[str, Catalog] = {}


def _directory() -> Path:
    return Path(__file__).parent / "locales"


def available() -> tuple[str, ...]:
    names = tuple(sorted(path.stem for path in _directory().glob("*.json")))
    return names or (DEFAULT,)


def catalog(locale: str) -> Catalog:
    code = locale if locale in available() else DEFAULT
    if code not in _catalogs:
        path = _directory() / f"{code}.json"
        loaded: object = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        _catalogs[code] = cast(Catalog, loaded) if isinstance(loaded, dict) else {}
    return _catalogs[code]


def _lookup(data: Catalog, key: str) -> str | None:
    current: Any = data
    for part in key.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = cast(Catalog, current)[part]
    return current if isinstance(current, str) else None


def _plural_other(_n: int) -> str:
    return "other"


def _plural_french(n: int) -> str:
    return "one" if n <= 1 else "other"


def _plural_slavic(n: int) -> str:
    mod10, mod100 = n % 10, n % 100
    if mod10 == 1 and mod100 != 11:
        return "one"
    if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14:
        return "few"
    return "many"


def _plural_polish(n: int) -> str:
    if n == 1:
        return "one"
    mod10, mod100 = n % 10, n % 100
    if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14:
        return "few"
    return "many"


def _plural_czech(n: int) -> str:
    if n == 1:
        return "one"
    if 2 <= n <= 4:
        return "few"
    return "other"


def _plural_arabic(n: int) -> str:
    if n == 0:
        return "zero"
    if n == 1:
        return "one"
    if n == 2:
        return "two"
    mod100 = n % 100
    if 3 <= mod100 <= 10:
        return "few"
    if 11 <= mod100 <= 99:
        return "many"
    return "other"


def _plural_slovenian(n: int) -> str:
    mod100 = n % 100
    if mod100 == 1:
        return "one"
    if mod100 == 2:
        return "two"
    if mod100 in {3, 4}:
        return "few"
    return "other"


def _plural_lithuanian(n: int) -> str:
    mod10, mod100 = n % 10, n % 100
    teen = 11 <= mod100 <= 19
    if mod10 == 1 and not teen:
        return "one"
    if 2 <= mod10 <= 9 and not teen:
        return "few"
    return "other"


def _plural_romanian(n: int) -> str:
    if n == 1:
        return "one"
    if n == 0 or 2 <= n % 100 <= 19:
        return "few"
    return "other"


_PLURALS: dict[str, Callable[[int], str]] = dict.fromkeys(
    ("ja", "ko", "zh", "th", "vi", "id", "ms", "lo", "my", "km"), _plural_other
)
_PLURALS.update(
    dict.fromkeys(
        ("fr", "pt", "hi", "hy", "bn", "gu", "kn", "mr", "pa", "te", "fa"), _plural_french
    )
)
_PLURALS.update(dict.fromkeys(("ru", "uk", "be", "sr", "hr", "bs"), _plural_slavic))
_PLURALS.update({"pl": _plural_polish, "cs": _plural_czech, "sk": _plural_czech})
_PLURALS.update(
    {
        "ar": _plural_arabic,
        "sl": _plural_slovenian,
        "lt": _plural_lithuanian,
        "ro": _plural_romanian,
    }
)


def plural_category(locale: str, count: int) -> str:
    """Return the CLDR plural category for an integer count."""
    n = abs(int(count))
    language = locale.replace("_", "-").split("-", 1)[0].lower()
    handler = _PLURALS.get(language)
    if handler:
        return handler(n)
    return "one" if n == 1 else "other"


def interpolate(template: str, params: dict[str, object]) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        return str(params[name]) if name in params else match.group(0)

    return _PLACEHOLDER.sub(replace, template)


def current() -> str:
    return _LOCALE.get()


def set_locale(locale: str) -> Token[str]:
    code = locale if locale in available() else DEFAULT
    return _LOCALE.set(code)


def reset_locale(token: Token[str]) -> None:
    _LOCALE.reset(token)


def _quality(parameter: str) -> float:
    if not parameter.startswith("q="):
        return 1.0
    try:
        return float(parameter[2:])
    except ValueError:
        return 0.0


def _ranked_tags(header: str) -> list[tuple[float, int, str]]:
    ranked: list[tuple[float, int, str]] = []
    for index, part in enumerate(header.split(",")):
        item = part.strip()
        if not item:
            continue
        tag, _, rest = item.partition(";")
        ranked.append((_quality(rest.strip()), -index, tag.strip().lower()))
    ranked.sort(reverse=True)
    return ranked


def _match_tag(tag: str, offered: dict[str, str]) -> str | None:
    if tag in offered:
        return offered[tag]
    prefix = tag.split("-", 1)[0]
    if prefix in offered:
        return offered[prefix]
    for code, original in offered.items():
        if code.split("-", 1)[0] == prefix:
            return original
    return None


def negotiate(header: str | None) -> str:
    if not header:
        return DEFAULT
    offered = {code.lower(): code for code in available()}
    for quality, _, tag in _ranked_tags(header):
        if quality <= 0 or tag == "*":
            continue
        matched = _match_tag(tag, offered)
        if matched:
            return matched
    return DEFAULT


def t(key: str, /, **params: object) -> str:
    locale = current()
    text: str | None = None
    count = params.get("count")
    if isinstance(count, int):
        category = plural_category(locale, count)
        text = _lookup(catalog(locale), f"{key}.{category}") or _lookup(
            catalog(DEFAULT), f"{key}.{category}"
        )
        if text is None:
            text = _lookup(catalog(locale), f"{key}.other") or _lookup(
                catalog(DEFAULT), f"{key}.other"
            )
    if text is None:
        text = _lookup(catalog(locale), key) or _lookup(catalog(DEFAULT), key)
    if text is None:
        return key
    return interpolate(text, params)


def display(text: str) -> str:
    """Translate a catalog key; leave other stored text unchanged."""
    found = _lookup(catalog(current()), text) or _lookup(catalog(DEFAULT), text)
    return found if found is not None else text


@contextlib.contextmanager
def person_locale() -> Generator[None]:
    """Use this person's saved language while rendering mail or alerts."""
    token = set_locale(language())
    try:
        yield
    finally:
        reset_locale(token)


def format_long_date(when: datetime.date | None = None) -> str:
    day = when or datetime.date.today()
    month = t(f"month.{day.month}")
    if current().split("-", 1)[0] == "en":
        return f"{month} {day.day}, {day.year}"
    return f"{day.day} {month} {day.year}"


def saved() -> str | None:
    path = storage.record_file(FILE)
    if not path.exists():
        return None
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(stored, dict):
        return None
    value = cast(Catalog, stored).get("language")
    return value if isinstance(value, str) and value in available() else None


def language() -> str:
    return saved() or DEFAULT


def save_language(value: object) -> dict[str, str]:
    if not isinstance(value, str) or value not in available():
        raise Unavailable("error.unknown_language", 400)
    write_private(storage.record_file(FILE), {"language": value})
    return {"language": value}


def view() -> dict[str, str]:
    return {"language": language()}
