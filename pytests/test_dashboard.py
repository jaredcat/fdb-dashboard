"""End-to-end checks of the HTTP API against made-up data."""

import http.client
import json
import os
import tempfile
import threading
import unittest
from importlib.metadata import version
from pathlib import Path
from typing import Any
from unittest import mock

from fuck_data_brokers import storage

from fdb_dashboard import core, demo, digest, server


class Base(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.people = demo.seed(str(root))
        self.people["john"]["users"] = ["admin"]
        self.people["sam"]["users"] = ["sam"]
        static = root / "static"
        (static / "assets").mkdir(parents=True)
        (static / "index.html").write_text("<title>app</title>")
        (static / "assets" / "app.js").write_text("//")
        users = root / "users.json"
        users.write_text(json.dumps({"sam": server.hash_password("another-password-long")}))
        env = mock.patch.dict(
            os.environ,
            {
                "FDB_DASHBOARD_DEMO": "1",
                "FDB_DASHBOARD_PASSWORD": "test-password-long",
                "FDB_DASHBOARD_USERS_FILE": str(users),
                "FDB_DASHBOARD_PEOPLE": json.dumps(self.people),
                "FDB_DASHBOARD_STATIC": str(static),
                "FDB_HOME": self.people["john"]["home"],
            },
        )
        env.start()
        self.addCleanup(env.stop)
        for name in (
            "FDB_DASHBOARD_URL",
            "FDB_DASHBOARD_AUTH",
            "FDB_DASHBOARD_CONFIG",
            "FDB_DASHBOARD_CONFIG_DIR",
            "FDB_DASHBOARD_DATA_DIR",
            "FDB_DASHBOARD_ADMINS",
            "FDB_DASHBOARD_PASSWORD_FILE",
            "FDB_DASHBOARD_USERNAME",
        ):
            os.environ.pop(name, None)

    def start(self) -> None:  # NOSONAR(S5899) - helper for subclasses
        app = server.Server(("127.0.0.1", 0))
        thread = threading.Thread(target=app.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(app.server_close)
        self.addCleanup(app.shutdown)
        self.port = app.server_address[1]
        self.running = app

    def request(
        self,
        path: str,
        body: object = None,
        cookie: str = "",
        headers: dict[str, str] | None = None,
        csrf: bool = True,
    ) -> tuple[int, Any, http.client.HTTPMessage]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        sent = dict(headers or {})
        if cookie:
            sent["Cookie"] = cookie
        if body is not None and csrf:
            sent["X-FDB-CSRF"] = "1"
        connection.request(
            "GET" if body is None else "POST",
            path,
            None if body is None else json.dumps(body),
            sent,
        )
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        if response.headers["Content-Type"] == "application/json":
            raw = json.loads(raw)
        return response.status, raw, response.headers

    def login(self, user: str = "admin", password: str = "test-password-long") -> str:  # noqa: S107 - test password
        status, _, headers = self.request("/api/login", {"username": user, "password": password})
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";")[0]


class Api(Base):
    def setUp(self) -> None:
        super().setUp()
        self.start()

    def test_static(self) -> None:
        status, body, headers = self.request("/john")
        self.assertEqual((status, body), (200, b"<title>app</title>"))
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.request("/assets/app.js")[0], 200)
        self.assertEqual(self.request("/assets/../../users.json")[0], 404)
        self.assertEqual(self.request("/health")[1], {"ok": True})
        self.assertEqual(self.request("/admin")[0], 200)

    def test_access(self) -> None:
        status, session, _ = self.request("/api/session")
        self.assertEqual((status, session["user"], session["people"]), (200, None, []))
        self.assertEqual(self.request("/api/people/john")[0], 401)
        self.assertEqual(
            self.request("/api/login", {"username": "admin", "password": "wrong"})[0], 401
        )
        admin = self.login()
        self.assertEqual(self.request("/api/people/john", cookie=admin)[0], 200)
        self.assertEqual(self.request("/api/people/sam", cookie=admin)[0], 404)
        self.assertEqual(self.request("/api/people/john/refresh", {}, admin, csrf=False)[0], 403)
        cross = {"Origin": "https://elsewhere.example.com"}
        self.assertEqual(self.request("/api/people/john/refresh", {}, admin, cross)[0], 403)
        self.assertEqual(self.request("/api/logout", {}, admin)[0], 200)
        self.assertEqual(self.request("/api/people/john", cookie=admin)[0], 401)
        sam = self.login("sam", "another-password-long")
        self.assertEqual(self.request("/api/people/sam", cookie=sam)[0], 200)
        self.assertEqual(self.request("/api/people/john/email/mail-00000003", cookie=sam)[0], 404)

    def test_demo_admin_is_read_only(self) -> None:
        admin = self.login()
        session = self.request("/api/session", cookie=admin)[1]
        self.assertTrue(session["admin"])
        self.assertTrue(session["demo"])
        status, listed, _ = self.request("/api/admin/people", cookie=admin)
        self.assertEqual(status, 200, listed)
        self.assertEqual({person["slug"] for person in listed["people"]}, {"john", "sam"})
        self.assertEqual(self.request("/api/admin/settings", cookie=admin)[0], 200)
        self.assertEqual(self.request("/api/admin/oauth-client", cookie=admin)[0], 200)
        self.assertEqual(self.request("/api/admin/schedule?slug=john", cookie=admin)[0], 200)
        created = {"slug": "pat", "name": "Pat", "users": ["admin"], "groups": []}
        status, body, _ = self.request("/api/admin/people", created, admin)
        self.assertEqual((status, body["error"]), (400, "The demo does not save Admin changes."))
        self.assertEqual(
            self.request("/api/admin/access", {"slug": "john", "users": ["admin"]}, admin)[0],
            400,
        )
        self.assertEqual(self.request("/api/admin/invite", {"slug": "john"}, admin)[0], 400)
        self.assertEqual(
            self.request(
                "/api/admin/settings",
                {
                    "url": "",
                    "refresh_seconds": 1800,
                    "allow_private_mail": False,
                    "notify_transport": "",
                    "notify_url": "",
                    "notify_topic": "",
                    "notify_token": "",
                    "notify_events": {"loop_failed": True, "startup_error": True},
                },
                admin,
            )[0],
            400,
        )
        sam = self.login("sam", "another-password-long")
        self.assertFalse(self.request("/api/session", cookie=sam)[1]["admin"])
        self.assertEqual(self.request("/api/admin/people", cookie=sam)[0], 403)

    def test_versions(self) -> None:
        self.assertIsNone(self.request("/api/session")[1]["versions"])
        session = self.request("/api/session", cookie=self.login())[1]
        self.assertEqual(
            session["versions"],
            {"dashboard": version("fdb-dashboard"), "fdb": version("fuck-data-brokers")},
        )

    def test_release_tag_version(self) -> None:
        for tag, shown in (
            ("v1.2.0-rc.2", "1.2.0-rc.2"),
            ("v1.2.0", "1.2.0"),
            ("", version("fdb-dashboard")),
        ):
            os.environ["FDB_DASHBOARD_VERSION"] = tag
            fresh = server.Server(("127.0.0.1", 0), self.people)
            self.addCleanup(fresh.server_close)
            self.assertEqual(fresh.versions["dashboard"], shown)

    def test_rate_limit(self) -> None:
        for _ in range(10):
            self.request("/api/login", {"username": "admin", "password": "wrong"})
        self.assertEqual(
            self.request("/api/login", {"username": "admin", "password": "wrong"})[0], 429
        )

    def test_actions(self) -> None:
        admin = self.login()

        def view() -> dict[str, Any]:
            return self.request("/api/people/john", cookie=admin)[1]

        def act(action: str, key: str) -> None:
            items: list[dict[str, Any]] = view()["actions"] + view()["dismissed"]
            missing: dict[str, Any] = {}
            item = next((i for i in items if i["key"] == key), missing)
            status, body, _ = self.request(
                "/api/people/john/action",
                {"action": action, "key": key, "fingerprint": item.get("fingerprint", "")},
                admin,
            )
            self.assertEqual(status, 200, body)

        act("submit", "form-req-00000001")
        request = next(r for r in view()["requests"] if r["ref"] == "req-00000001")
        self.assertEqual(request["category"], "waiting")
        self.assertIn("You recorded the form as submitted.", json.dumps(request["history"]))
        act("submit", "mail-00000002")
        self.assertNotIn("mail-00000002", [i["key"] for i in view()["dismissed"]])
        act("dismiss", "mail-00000003")
        self.assertIn("mail-00000003", [i["key"] for i in view()["dismissed"]])
        act("restore", "mail-00000003")
        self.assertIn("mail-00000003", [i["key"] for i in view()["actions"]])
        act("handled", "mail-00000003")
        status, email, _ = self.request("/api/people/john/email/mail-00000003", cookie=admin)
        self.assertEqual(status, 200)
        self.assertIn("confirm", email["email_text"])
        self.assertEqual(self.request("/api/people/john/refresh", {}, admin)[0], 200)
        stale, body, _ = self.request(
            "/api/people/john/action",
            {"action": "dismiss", "key": "bounced-req-00000009", "fingerprint": "stale"},
            admin,
        )
        self.assertEqual(stale, 410, body)

    def test_commands(self) -> None:
        admin = self.login()

        def command(body: dict[str, Any]) -> tuple[int, Any]:
            return self.request("/api/people/john/command", body, admin)[:2]

        self.assertEqual(command({"command": "chase"})[0], 400)
        self.assertEqual(command({"command": "nothing", "confirm": True})[0], 400)
        self.assertEqual(command({"command": "send", "confirm": True})[0], 400)
        status, body = command(
            {"command": "skip", "confirm": True, "args": {"text": "Northstar Records"}}
        )
        self.assertEqual(status, 200, body)
        status, body = command(
            {
                "command": "add_broker",
                "confirm": True,
                "args": {"name": "Example Broker", "email": "privacy@example.com"},
            }
        )
        self.assertEqual((status, body["ok"]), (200, True), body)
        long_reply = "We have received your request. " + "é" * 50_000
        status, body = command(
            {
                "command": "reply",
                "confirm": True,
                "args": {"ref": "req-00000004", "text": long_reply},
            }
        )
        self.assertEqual((status, body["ok"]), (200, True), body)
        self.assertEqual(
            self.request("/api/people/john/action", {"pad": long_reply}, admin)[0], 400
        )


class Other(Base):
    def test_summary(self) -> None:
        os.environ["FDB_DASHBOARD_URL"] = "https://dashboard.example.com"
        with core.person():
            _, text, html = digest.render(storage.load(), digest.load(), ["Something broke"])
        self.assertIn("https://dashboard.example.com/john", text)
        self.assertIn("Open dashboard", html)
        self.assertIn("PROBLEMS TO CHECK", text)
        self.assertNotIn("/p/data-brokers/", text + html)
        self.assertNotIn("Northstar Records", text)

    def test_proxy(self) -> None:
        os.environ["FDB_DASHBOARD_AUTH"] = "proxy"
        header = {"X-authentik-username": "admin"}
        for trusted, status in (("10.0.0.0/8", 401), ("127.0.0.0/8", 200)):
            os.environ["FDB_DASHBOARD_TRUSTED_PROXIES"] = trusted
            self.start()
            self.assertEqual(self.request("/api/people/john", headers=header)[0], status)

    def test_needs_password(self) -> None:
        del os.environ["FDB_DASHBOARD_PASSWORD"]
        del os.environ["FDB_DASHBOARD_USERS_FILE"]
        with self.assertRaisesRegex(ValueError, "FDB_DASHBOARD_PASSWORD"):
            server.Server(("127.0.0.1", 0))


if __name__ == "__main__":
    unittest.main()
