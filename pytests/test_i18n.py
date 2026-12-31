"""Locale negotiation, catalogs, and a person's saved language."""

import json
import re
from pathlib import Path
from typing import Any, cast
from unittest import mock

from fuck_data_brokers import storage
from test_dashboard import Base

from fdb_dashboard import core, digest, i18n

ROOT = Path(__file__).resolve().parents[1]
KEY = re.compile(r"""(?:i18n\.)?\bt\(\s*["']([a-z][a-z0-9_.]+)["']""")
UNAVAILABLE = re.compile(r"""Unavailable\(\s*["']([a-z][a-z0-9_.]+)["']""")
MAPPED = re.compile(
    r"""["']((?:admin|action|app|auth|board|brokers|copy|dialog|digest|error|form|history|instance|language|legal|mailbox|month|nav|notify|outbox|place|profile|reply|result|schedule|status|theme|tools|weekday|wizard)\.[a-z][a-z0-9_.]*)["']"""
)


def _keys(data: object, prefix: str = "") -> set[str]:
    found: set[str] = set()
    if isinstance(data, dict):
        for name, value in cast("dict[str, Any]", data).items():
            path = f"{prefix}.{name}" if prefix else name
            if isinstance(value, str):
                found.add(path)
            else:
                found |= _keys(value, path)
    return found


def _english() -> dict[str, Any]:
    loaded = json.loads((ROOT / "fdb_dashboard" / "locales" / "en.json").read_text())
    if not isinstance(loaded, dict):
        raise TypeError("en.json must hold an object")
    return cast("dict[str, Any]", loaded)


class Runtime(Base):
    def test_negotiate_and_fallback(self) -> None:
        self.assertEqual(i18n.negotiate(None), "en")
        self.assertEqual(i18n.negotiate("fr-FR,fr;q=0.8"), "en")
        self.assertEqual(i18n.negotiate("en-US,en;q=0.9"), "en")
        token = i18n.set_locale("missing")
        try:
            self.assertEqual(i18n.current(), "en")
            self.assertEqual(i18n.t("error.busy"), "The dashboard is busy. Try again in a moment.")
            self.assertEqual(i18n.t("missing.key"), "missing.key")
        finally:
            i18n.reset_locale(token)

    def test_interpolation_and_plurals(self) -> None:
        self.assertEqual(i18n.t("auth.with_provider", name="Example"), "Sign in with Example")
        self.assertEqual(i18n.t("board.reply", count=1), "1 reply")
        self.assertEqual(i18n.t("board.reply", count=2), "2 replies")
        self.assertEqual(i18n.plural_category("en", 1), "one")
        self.assertEqual(i18n.plural_category("fr", 0), "one")
        self.assertEqual(i18n.plural_category("ru", 2), "few")
        self.assertEqual(i18n.plural_category("ru", 11), "many")
        self.assertEqual(i18n.plural_category("pl", 1), "one")
        self.assertEqual(i18n.plural_category("pl", 2), "few")
        self.assertEqual(i18n.plural_category("cs", 3), "few")
        self.assertEqual(i18n.plural_category("ar", 0), "zero")
        self.assertEqual(i18n.plural_category("ar", 2), "two")
        self.assertEqual(i18n.plural_category("sl", 2), "two")
        self.assertEqual(i18n.plural_category("lt", 21), "one")
        self.assertEqual(i18n.plural_category("ro", 0), "few")
        self.assertEqual(i18n.plural_category("ja", 1), "other")
        self.assertEqual(i18n.display("mailbox.check_failed"), i18n.t("mailbox.check_failed"))
        self.assertEqual(i18n.display("Already English"), "Already English")

    def test_person_language(self) -> None:
        with core.person():
            self.assertIsNone(i18n.saved())
            self.assertEqual(i18n.language(), "en")
            self.assertEqual(i18n.save_language("en"), {"language": "en"})
            self.assertEqual(i18n.saved(), "en")
            with self.assertRaises(core.Unavailable) as raised:
                i18n.save_language("zz")
            self.assertEqual(raised.exception.status, 400)
            self.assertEqual(str(raised.exception), "Choose a supported language.")

    def test_digest_and_notify_use_saved_language(self) -> None:
        english = _english()
        original = i18n.catalog

        def catalog(locale: str) -> dict[str, Any]:
            if locale != "xx":
                return original(locale)
            data = json.loads(json.dumps(english))
            data["digest"]["subject_none"] = "XX weekly digest"
            data["digest"]["subject_needed"] = {
                "one": "XX weekly digest: {count} action needed",
                "other": "XX weekly digest: {count} actions needed",
            }
            data["digest"]["heading"] = "XX heading"
            data["notify"]["job_failed"] = "XX job failed"
            return data

        with (
            mock.patch.object(i18n, "available", return_value=("en", "xx")),
            mock.patch.object(i18n, "catalog", side_effect=catalog),
            core.person(),
        ):
            i18n.save_language("xx")
            with i18n.person_locale():
                self.assertEqual(i18n.current(), "xx")
                subject, body, html = digest.render(storage.load(), digest.load())
                self.assertEqual(i18n.t("notify.job_failed"), "XX job failed")
            self.assertTrue(subject.startswith("XX weekly digest"))
            self.assertIn("XX heading", body + html)

    def test_catalog_completeness(self) -> None:
        keys = _keys(_english())
        used: set[str] = {f"weekday.{index}" for index in range(7)}
        used |= {f"month.{index}" for index in range(1, 13)}
        used |= {
            "mailbox.gmail",
            "mailbox.graph",
            "mailbox.smtp",
            "language.en",
            "brokers.copy_name",
            "brokers.copy_email",
            "brokers.copy_other_email",
            "brokers.copy_city",
            "brokers.copy_region",
            "brokers.copy_country",
            "brokers.copy_phone",
        }
        files = list((ROOT / "fdb_dashboard").glob("*.py")) + list((ROOT / "src").rglob("*.ts*"))
        for path in files:
            text = path.read_text()
            used |= set(KEY.findall(text))
            used |= set(UNAVAILABLE.findall(text))
            used |= {item for item in MAPPED.findall(text) if not item.endswith(".json")}
        missing = sorted(
            key
            for key in used
            if not key.endswith((".", "_"))
            and key not in keys
            and f"{key}.one" not in keys
            and f"{key}.other" not in keys
        )
        self.assertEqual(missing, [])


class Api(Base):
    def setUp(self) -> None:
        super().setUp()
        self.start()

    def test_english_without_header(self) -> None:
        status, body, _ = self.request("/api/login", {"username": "admin", "password": "wrong"})
        self.assertEqual((status, body["error"]), (401, "Incorrect username or password."))
        cookie = self.login()
        board = self.request("/api/people/john", cookie=cookie)[1]
        self.assertIsNone(board["language"])
        self.assertTrue(any(row["status_label"] for row in board["requests"]))
        self.assertEqual(
            self.request("/api/people/john", cookie=cookie, headers={"Accept-Language": "fr"})[0],
            200,
        )

    def test_save_language(self) -> None:
        cookie = self.login()
        self.assertEqual(
            self.request("/api/people/john/language", cookie=cookie)[1],
            {"language": "en"},
        )
        self.assertEqual(
            self.request("/api/people/john/language", {"language": "zz"}, cookie)[0],
            400,
        )
        saved = self.request("/api/people/john/language", {"language": "en"}, cookie)[1]
        self.assertEqual(saved, {"language": "en"})
        self.assertEqual(self.request("/api/people/john", cookie=cookie)[1]["language"], "en")
        with core.person():
            self.assertEqual(i18n.language(), "en")
