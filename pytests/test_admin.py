"""Checks of first-run setup, people, invites and saved sign-in clients."""

import json
import os
import stat
import time
from pathlib import Path
from typing import Any
from unittest import mock

from fuck_data_brokers import mailsettings, storage
from test_dashboard import Base
from test_onboarding import NEW

from fdb_dashboard import admin, config, core, mailsetup, oidc, server

PASSWORD = "a-long-test-password"  # noqa: S105 - test password
PEOPLE = "/api/admin/people"
CLIENT = "/api/admin/oauth-client"
GMAIL = "123-abc.apps.googleusercontent.com"
GRAPH = "00000000-1111-2222-3333-444444444444"


class Managed(Base):
    def setUp(self) -> None:
        super().setUp()
        self.root = Path(self.people["john"]["home"]).parent
        self.config = self.root / "config"
        self.data = self.root / "new-data"
        for name in (
            "FDB_DASHBOARD_PEOPLE",
            "FDB_DASHBOARD_PASSWORD",
            "FDB_DASHBOARD_USERS_FILE",
            "FDB_DASHBOARD_ADMINS",
            *mailsetup.OVERRIDES,
            *(f"FDB_{name}" for name in ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET")),
            *(f"FDB_{name}" for name in ("GRAPH_CLIENT_ID", "GRAPH_TENANT")),
        ):
            os.environ.pop(name, None)
        os.environ.update(
            FDB_DASHBOARD_DEMO="0",
            FDB_DASHBOARD_CONFIG_DIR=str(self.config),
            FDB_DASHBOARD_DATA_DIR=str(self.data),
        )

    def start(self) -> None:
        super().start()
        self.app = self.running

    def save(self, name: str, value: object) -> None:
        self.config.mkdir(exist_ok=True)
        (self.config / name).write_text(json.dumps(value))

    def saved(self, name: str) -> dict[str, Any]:
        return json.loads((self.config / name).read_text())

    def bootstrap(self) -> str:  # NOSONAR(S5899) - helper for subclasses
        self.start()
        body = {"code": self.app.auth.setup_code, "username": "owner", "password": PASSWORD}
        status, shown, headers = self.request("/api/bootstrap", body)
        self.assertEqual(status, 200, shown)
        return headers["Set-Cookie"].split(";")[0]

    def create(self, cookie: str, slug: str = "robin", **more: object) -> tuple[int, Any]:
        body = {"slug": slug, "name": slug.title(), **more}
        return self.request(PEOPLE, body, cookie)[:2]

    def token(self, cookie: str, slug: str = "robin") -> str:
        status, body, _ = self.request("/api/admin/invite", {"slug": slug}, cookie)
        self.assertEqual(status, 200, body)
        return body["url"].split("/invite#")[1]


class Bootstrap(Managed):
    def test_first_account(self) -> None:
        self.start()
        session = self.request("/api/session")[1]
        self.assertTrue(session["bootstrap"])
        self.assertFalse(session["admin"])
        self.assertNotIn(self.app.auth.setup_code, json.dumps(session))
        account = {"username": "owner", "password": PASSWORD}
        wrong = {**account, "code": "wrong"}
        self.assertEqual(self.request("/api/bootstrap", wrong)[0], 403)
        good = {**account, "code": self.app.auth.setup_code}
        self.assertEqual(self.request("/api/bootstrap", good, csrf=False)[0], 403)
        self.assertEqual(self.request("/api/bootstrap", {**good, "password": "short"})[0], 400)
        status, _, headers = self.request("/api/bootstrap", good)
        self.assertEqual(status, 200)
        session = self.request("/api/session", cookie=headers["Set-Cookie"].split(";")[0])[1]
        self.assertEqual((session["user"], session["admin"]), ("owner", True))
        self.assertFalse(session["bootstrap"])
        self.assertEqual(self.request("/api/bootstrap", good)[0], 409)

        self.assertNotIn(PASSWORD, (self.config / "users.json").read_text())
        for name in ("users.json", "instance.json"):
            self.assertEqual(stat.S_IMODE((self.config / name).stat().st_mode), 0o600)
        self.start()
        self.assertEqual(self.app.auth.setup_code, "")
        cookie = self.login("owner", PASSWORD)
        self.assertTrue(self.request("/api/session", cookie=cookie)[1]["admin"])

    def test_attempts_are_limited(self) -> None:
        self.start()
        body = {"code": "wrong", "username": "owner", "password": PASSWORD}
        found = [self.request("/api/bootstrap", body)[0] for _ in range(11)]
        self.assertEqual(found, [403] * 10 + [429])

    def test_off_without_config_directory(self) -> None:
        del os.environ["FDB_DASHBOARD_CONFIG_DIR"]
        os.environ["FDB_DASHBOARD_PEOPLE"] = json.dumps(self.people)
        with self.assertRaisesRegex(ValueError, "FDB_DASHBOARD_PASSWORD"):
            server.Server(("127.0.0.1", 0))
        os.environ["FDB_DASHBOARD_PASSWORD"] = "test-password-long"  # noqa: S105 - test password
        self.start()
        cookie = self.login()
        self.assertFalse(self.request("/api/session", cookie=cookie)[1]["admin"])
        self.assertEqual(self.request(PEOPLE, cookie=cookie)[0], 404)
        self.assertEqual(self.request("/api/bootstrap", {}, cookie)[0], 404)
        self.assertEqual(self.request("/api/invite", {}, cookie)[0], 404)


class Admins(Managed):
    def test_access(self) -> None:
        cookie = self.bootstrap()
        self.assertEqual(self.request(PEOPLE)[0], 401)
        self.assertEqual(self.create(cookie)[0], 200)
        self.assertEqual(self.request("/api/people/robin", cookie=cookie)[0], 404)
        token = self.token(cookie)
        body = {"token": token, "username": "robin", "password": PASSWORD}
        invitee = self.request("/api/invite", body)[2]["Set-Cookie"].split(";")[0]
        self.assertFalse(self.request("/api/session", cookie=invitee)[1]["admin"])
        for path, sent in (
            (PEOPLE, None),
            (PEOPLE, {"slug": "x", "name": "X"}),
            ("/api/admin/invite", {"slug": "robin"}),
            ("/api/admin/access", {"slug": "robin", "users": ["robin"]}),
            (CLIENT, None),
            (CLIENT, {"provider": "gmail"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, sent, invitee)[0], 403)
        self.assertEqual(self.request(PEOPLE, {}, cookie, csrf=False)[0], 403)
        self.assertEqual(self.request("/api/people/robin", cookie=cookie)[0], 404)

    def test_named_admins(self) -> None:
        os.environ["FDB_DASHBOARD_PASSWORD"] = PASSWORD
        self.start()
        self.assertTrue(self.app.auth.is_admin("admin"))
        os.environ["FDB_DASHBOARD_ADMINS"] = "sam, alex"
        self.start()
        self.assertFalse(self.app.auth.is_admin("admin"))
        self.assertTrue(self.app.auth.is_admin("alex"))

    def test_saved_admins_need_password_mode(self) -> None:
        self.save("instance.json", {"admins": ["owner"]})
        os.environ.update(FDB_DASHBOARD_AUTH="proxy", FDB_DASHBOARD_TRUSTED_PROXIES="127.0.0.0/8")
        self.start()
        header = {"X-authentik-username": "owner"}
        self.assertFalse(self.request("/api/session", headers=header)[1]["admin"])

    def test_people(self) -> None:
        cookie = self.bootstrap()
        for slug in ("admin", "invite", "api", "Robin", "../x", "", "a b"):
            with self.subTest(slug=slug):
                self.assertEqual(self.create(cookie, slug)[0], 400)
        self.assertEqual(self.create(cookie, users=["someone"])[0], 400)
        status, body = self.create(cookie, "mine", users=["owner"])
        self.assertEqual(status, 200, body)
        self.assertFalse(body["people"][0]["invitable"])
        self.assertEqual(self.create(cookie, "mine")[0], 409)
        self.assertEqual(stat.S_IMODE((self.data / "mine").stat().st_mode), 0o700)
        self.assertFalse(self.request("/api/people/mine", cookie=cookie)[1]["configured"])

        (self.data / "old").mkdir()
        (self.data / "old" / "state.json").write_text("{}")
        self.assertEqual(self.create(cookie, "old")[0], 409)
        self.assertEqual(list(self.saved("people.json")), ["mine"])

        with mock.patch.object(config, "write", side_effect=OSError("full")):
            self.assertEqual(self.create(cookie, "robin")[0], 500)
        self.assertFalse((self.data / "robin").exists())
        self.assertNotIn("robin", self.app.people)

    def test_edits_on_disk_are_kept(self) -> None:
        cookie = self.bootstrap()
        self.save("people.json", {"sam": {"home": self.people["sam"]["home"], "users": ["sam"]}})
        self.assertEqual(self.create(cookie)[0], 200)
        self.assertEqual(list(self.saved("people.json")), ["sam", "robin"])
        (self.config / "people.json").write_text("{broken")
        self.assertEqual(self.create(cookie, "next")[0], 500)
        self.assertEqual((self.config / "people.json").read_text(), "{broken")

    def test_proxy_people(self) -> None:
        os.environ.update(
            FDB_DASHBOARD_AUTH="proxy",
            FDB_DASHBOARD_TRUSTED_PROXIES="127.0.0.0/8",
            FDB_DASHBOARD_ADMINS="owner",
        )
        self.start()
        owner = {"X-authentik-username": "owner"}

        def post(path: str, body: dict[str, Any]) -> int:
            return self.request(path, body, headers=owner)[0]

        robin: dict[str, Any] = {"slug": "robin", "name": "Robin"}
        self.assertEqual(post(PEOPLE, robin), 400)
        self.assertEqual(post(PEOPLE, {**robin, "users": ["*"]}), 400)
        self.assertEqual(post(PEOPLE, {**robin, "users": ["robin"]}), 200)
        self.assertEqual(post("/api/admin/invite", {"slug": "robin"}), 400)
        self.assertEqual(post("/api/invite", {"token": "x"}), 404)
        user = {"X-authentik-username": "robin"}
        self.assertEqual(self.request("/api/people/robin", headers=user)[0], 200)
        self.assertEqual(self.request("/api/people/robin", headers=owner)[0], 404)

    def test_edit_access(self) -> None:
        cookie = self.bootstrap()
        self.assertEqual(self.create(cookie, "mine", users=["owner"])[0], 200)
        self.assertEqual(self.create(cookie)[0], 200)
        token = self.token(cookie)
        body = {"token": token, "username": "robin", "password": PASSWORD}
        invitee = self.request("/api/invite", body)[2]["Set-Cookie"].split(";")[0]
        access = "/api/admin/access"
        self.assertEqual(self.request("/api/people/robin", cookie=cookie)[0], 404)
        self.assertEqual(
            self.request(access, {"slug": "missing", "users": ["owner"]}, cookie)[0], 404
        )
        self.assertEqual(self.request(access, {"slug": "robin", "users": ["*"]}, cookie)[0], 400)
        self.assertEqual(
            self.request(
                access, {"slug": "robin", "users": ["robin"], "groups": ["family"]}, cookie
            )[0],
            400,
        )
        self.assertEqual(
            self.request(access, {"slug": "robin", "users": ["bad name"]}, cookie)[0], 400
        )
        status, listed, _ = self.request(
            access, {"slug": "robin", "users": ["robin", "owner"]}, cookie
        )
        self.assertEqual(status, 200, listed)
        robin = next(person for person in listed["people"] if person["slug"] == "robin")
        self.assertEqual(robin["users"], ["robin", "owner"])
        saved = self.saved("people.json")["robin"]
        self.assertEqual((saved["name"], saved["users"]), ("Robin", ["robin", "owner"]))
        self.assertEqual(self.request("/api/people/robin", cookie=cookie)[0], 200)
        self.assertEqual(self.request("/api/people/robin", cookie=invitee)[0], 200)
        session = self.request("/api/session", cookie=cookie)[1]
        self.assertEqual({person["slug"] for person in session["people"]}, {"mine", "robin"})
        self.assertEqual(self.request(access, {"slug": "robin", "users": []}, cookie)[0], 200)
        self.assertTrue(
            next(
                person
                for person in self.request(PEOPLE, cookie=cookie)[1]["people"]
                if person["slug"] == "robin"
            )["invitable"]
        )
        self.assertEqual(self.request("/api/people/robin", cookie=invitee)[0], 404)

    def test_edit_proxy_access(self) -> None:
        os.environ.update(
            FDB_DASHBOARD_AUTH="proxy",
            FDB_DASHBOARD_TRUSTED_PROXIES="127.0.0.0/8",
            FDB_DASHBOARD_ADMINS="owner",
            FDB_DASHBOARD_PROXY_GROUPS_HEADER="X-authentik-groups",
        )
        self.start()
        owner = {"X-authentik-username": "owner"}
        access = "/api/admin/access"
        self.assertEqual(
            self.request(
                PEOPLE, {"slug": "robin", "name": "Robin", "users": ["robin"]}, headers=owner
            )[0],
            200,
        )
        self.assertEqual(self.request("/api/people/robin", headers=owner)[0], 404)
        self.assertEqual(self.request(access, {"slug": "robin"}, headers=owner)[0], 400)
        self.assertEqual(
            self.request(access, {"slug": "robin", "users": ["*"]}, headers=owner)[0], 400
        )
        self.assertEqual(
            self.request(access, {"slug": "missing", "users": ["robin"]}, headers=owner)[0], 404
        )
        status, listed, _ = self.request(
            access, {"slug": "robin", "users": ["robin", "owner"]}, headers=owner
        )
        self.assertEqual(status, 200, listed)
        self.assertEqual(self.request("/api/people/robin", headers=owner)[0], 200)
        self.assertEqual(
            self.request("/api/people/robin", headers={"X-authentik-username": "robin"})[0],
            200,
        )
        self.assertEqual(
            self.request(access, {"slug": "robin", "groups": ["family"]}, headers=owner)[0], 200
        )
        helper = {"X-authentik-username": "alex", "X-authentik-groups": "family"}
        self.assertEqual(self.request("/api/people/robin", headers=helper)[0], 200)
        self.assertEqual(
            self.request("/api/people/robin", headers={"X-authentik-username": "alex"})[0],
            404,
        )

    def test_oidc_learns_new_people(self) -> None:
        os.environ.update(
            FDB_DASHBOARD_AUTH="oidc",
            FDB_DASHBOARD_URL="https://dashboard.example.com",
            FDB_DASHBOARD_OIDC_ISSUER="https://auth.example.com",
            FDB_DASHBOARD_OIDC_CLIENT_ID="client",
            FDB_DASHBOARD_ADMINS="owner",
        )
        self.start()
        provider: oidc.Provider = self.app.auth.oidc
        self.assertEqual(provider.back("/admin"), "/admin")
        self.assertEqual(provider.back("/robin"), "/")
        admin.create(self.app, {"slug": "robin", "name": "Robin", "groups": ["family"]}, "owner")
        self.assertEqual(
            provider.back("/robin?view=settings&tab=all"), "/robin?view=settings&tab=all"
        )
        self.assertEqual(provider.groups, {"family"})
        admin.update(self.app, {"slug": "robin", "users": ["robin"], "groups": ["helpers"]})
        self.assertEqual(provider.groups, {"helpers"})
        self.assertEqual(self.app.people["robin"]["users"], ["robin"])


class Invites(Managed):
    def setUp(self) -> None:
        super().setUp()
        self.admin = self.bootstrap()
        self.assertEqual(self.create(self.admin)[0], 200)

    def accept(self, token: str, username: str = "robin", **more: object) -> int:
        body = {"token": token, "username": username, "password": PASSWORD, **more}
        return self.request("/api/invite", body)[0]

    def test_whole_path(self) -> None:
        token = self.token(self.admin)
        self.assertNotIn(token, (self.config / "invites.json").read_text())
        status, body, headers = self.request("/api/invite", {"token": token})
        self.assertEqual((status, body), (200, {"slug": "robin", "name": "Robin"}))
        self.assertIsNone(headers["Set-Cookie"])
        self.assertEqual(self.accept(token, password="short"), 400)  # noqa: S106 - test value
        self.assertEqual(self.accept(token), 200)
        self.assertEqual(self.accept(token, "other"), 410)
        self.assertEqual(self.request("/api/admin/invite", {"slug": "robin"}, self.admin)[0], 409)

        self.start()
        cookie = self.login("robin", PASSWORD)
        session = self.request("/api/session", cookie=cookie)[1]
        self.assertEqual([p["slug"] for p in session["people"]], ["robin"])
        with mock.patch("fuck_data_brokers.roster.load_brokers"):
            status, body, _ = self.request("/api/people/robin/profile", NEW, cookie)
        self.assertEqual(status, 200, body)
        listed = self.request(PEOPLE, cookie=self.login("owner", PASSWORD))[1]["people"][0]
        self.assertTrue(listed["configured"])
        self.assertNotIn("robin.privacy@example.com", json.dumps(listed))

    def test_replaced_and_expired(self) -> None:
        first, second = self.token(self.admin), self.token(self.admin)
        self.assertEqual(self.accept(first), 410)
        with mock.patch.object(admin.time, "time", return_value=time.time() + 8 * 86400):
            self.assertEqual(self.accept(second), 410)
        self.assertEqual(self.accept(second), 200)

    def test_usernames(self) -> None:
        self.app.auth.admins.add("boss")
        self.save(
            "people.json",
            {
                **self.saved("people.json"),
                "sam": {"home": self.people["sam"]["home"], "users": ["sam"]},
            },
        )
        self.app.people = config.people()
        token = self.token(self.admin)
        for name in ("owner", "OWNER", "boss", "sam"):
            with self.subTest(name=name):
                self.assertEqual(self.accept(token, name), 409)
        for name in ("*", "", "a b", "x" * 65):
            with self.subTest(name=name):
                self.assertEqual(self.accept(token, name), 400)

    def test_open_dashboard_blocks_invites(self) -> None:
        token = self.token(self.admin)
        everyone = {"home": self.people["sam"]["home"], "name": "Sam", "users": ["*"]}
        self.save("people.json", {**self.saved("people.json"), "sam": everyone})
        self.app.people = config.people()
        self.assertEqual(self.request("/api/admin/invite", {"slug": "robin"}, self.admin)[0], 409)
        self.assertEqual(self.accept(token), 409)


class OAuthClients(Managed):
    def setUp(self) -> None:
        super().setUp()
        self.admin = self.bootstrap()

    def post(self, **body: str) -> tuple[int, Any]:
        return self.request(CLIENT, body, self.admin)[:2]

    def test_saved_clients(self) -> None:
        self.assertEqual(self.post(provider="gmail", client_id="nope")[0], 400)
        self.assertEqual(self.post(provider="gmail", client_id=GMAIL)[0], 400)
        status, body = self.post(provider="gmail", client_id=GMAIL, client_secret="hidden")  # noqa: S106 - test value
        self.assertEqual(status, 200, body)
        self.assertNotIn("hidden", json.dumps(body))
        self.assertTrue(body["gmail"]["ready"])
        self.assertTrue(body["gmail"]["redirect"].endswith("/api/oauth/gmail/callback"))
        self.assertEqual(self.post(provider="gmail", client_id=GMAIL)[0], 200)
        self.assertEqual(self.post(provider="graph", client_id=GRAPH, tenant="a/b")[0], 400)
        self.assertEqual(self.post(provider="graph", client_id=GRAPH)[0], 200)
        found = mailsetup.clients()
        self.assertEqual((found["gmail"].client_id, found["gmail"].secret), (GMAIL, "hidden"))
        self.assertEqual(found["graph"].tenant, "common")
        self.assertEqual(self.post(provider="gmail", client_id="")[0], 200)
        self.assertEqual(list(mailsetup.clients()), ["graph"])
        self.assertEqual(self.saved("instance.json")["admins"], ["owner"])

    def test_environment_wins(self) -> None:
        self.post(provider="gmail", client_id=GMAIL, client_secret="hidden")  # noqa: S106 - test value
        os.environ.update(FDB_GMAIL_CLIENT_ID="env.example", FDB_GMAIL_CLIENT_SECRET="env-secret")  # noqa: S106 - test value
        self.assertEqual(mailsetup.clients()["gmail"].client_id, "env.example")
        status, body = self.post(provider="gmail", client_id=GMAIL, client_secret="other")  # noqa: S106 - test value
        self.assertEqual(status, 409, body)
        shown = self.request(CLIENT, cookie=self.admin)[1]
        self.assertTrue(shown["gmail"]["managed"])
        self.assertNotIn("env-secret", json.dumps(shown))

    def test_secret_follows_matching_mailbox(self) -> None:
        self.post(provider="gmail", client_id=GMAIL, client_secret="hidden")  # noqa: S106 - test value
        home = self.people["john"]["home"]
        for client, expected in ((GMAIL, "hidden"), ("other", None)):
            with core.person(home):
                mailsettings.save(
                    {"email": "john@example.com", "transport": "gmail", "client_id": client}
                )
            with self.subTest(client=client), core.person(home, shared=True):
                self.assertEqual(os.environ.get("FDB_GMAIL_CLIENT_SECRET"), expected)
        self.assertNotIn("FDB_GMAIL_CLIENT_SECRET", os.environ)


class Files(Managed):
    def test_startup_checks(self) -> None:
        def start() -> None:
            server.Server(("127.0.0.1", 0)).server_close()

        start()
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o700)
        for name, text in (("people.json", "{"), ("invites.json", "[]"), ("users.json", "3")):
            (self.config / name).write_text(text)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                start()
            (self.config / name).unlink()
        self.save("people.json", {"admin": {"home": str(self.data)}})
        with self.assertRaisesRegex(ValueError, "admin"):
            start()
        (self.config / "people.json").unlink()
        os.environ["FDB_DASHBOARD_PEOPLE"] = "{}"
        with self.assertRaisesRegex(ValueError, "replaces"):
            start()
        del os.environ["FDB_DASHBOARD_PEOPLE"]
        user = os.geteuid()
        with (
            mock.patch("os.geteuid", return_value=user + 1),
            self.assertRaisesRegex(ValueError, f"FDB_UID={user}"),
        ):
            start()
        self.assertEqual(list(config.data_directory().glob(".check-*")), [])
        del os.environ["FDB_DASHBOARD_DATA_DIR"]
        with self.assertRaisesRegex(ValueError, "FDB_DASHBOARD_DATA_DIR"):
            start()

    def test_page_names_stay_free_without_config_directory(self) -> None:
        del os.environ["FDB_DASHBOARD_CONFIG_DIR"]
        os.environ["FDB_DASHBOARD_PEOPLE"] = json.dumps({"admin": {"home": str(self.data)}})
        self.assertEqual(list(config.people()), ["admin"])

    def test_demo_ignores_config_directory(self) -> None:
        self.save("instance.json", {"oauth": {"gmail": {"client_id": GMAIL, "client_secret": "x"}}})
        os.environ["FDB_DASHBOARD_DEMO"] = "1"
        self.assertFalse(config.managed())
        self.assertTrue(config.admin_enabled())
        self.assertEqual(config.oauth_client("gmail"), {})
        with self.assertRaises(ValueError):
            config.write("people.json", {})
        with self.assertRaisesRegex(ValueError, "admin"):
            config.parse({"admin": {"home": str(self.data)}})


class Fixes(Base):
    def test_odd_cookie(self) -> None:
        self.start()
        cookie = "x{y}=1; " + self.login()
        status, session, _ = self.request("/api/session", cookie=cookie)
        self.assertEqual((status, session["user"]), (200, "admin"))

    def test_unreadable_mail_settings(self) -> None:
        os.environ.update(FDB_GMAIL_CLIENT_ID=GMAIL, FDB_GMAIL_CLIENT_SECRET="secret")  # noqa: S106 - test value
        with core.person():
            path = storage.record_file("mail.json")
            path.write_text("{broken")
            path.chmod(0o600)
        self.start()
        cookie = self.login()
        self.assertEqual(self.request("/api/people/john", cookie=cookie)[0], 200)
        status, body, _ = self.request("/api/people/john/mail", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn("Disconnect", body["problem"])
