"""Checks of connecting mailboxes from the browser."""

import json
import os
import smtplib
import unittest
import urllib.parse
from typing import Any
from unittest import mock

from fuck_data_brokers import cloudmail, errors, formcheck, gmail, mailapi, mailsettings, storage
from test_dashboard import Base

from fdb_dashboard import core, mailsetup, onboarding

MAIL = "/api/people/john/mail"
SMTP = {
    "smtp_server": "smtp.example.com",
    "smtp_security": "starttls",
    "imap_server": "imap.example.com",
    "imap_security": "ssl",
    "username": "john@example.com",
    "password": "app-password",
}


class MailSetup(Base):
    def setUp(self) -> None:
        super().setUp()
        for name in (*mailsetup.OVERRIDES, "FDB_DASHBOARD_ALLOW_PRIVATE_MAIL", "FDB_GRAPH_TENANT"):
            os.environ.pop(name, None)
        os.environ.update(
            FDB_DASHBOARD_DEMO="0",
            FDB_GMAIL_CLIENT_ID="shared.apps.googleusercontent.com",
            FDB_GMAIL_CLIENT_SECRET="instance-secret",  # noqa: S106 - test value
            FDB_GRAPH_CLIENT_ID="graph-client",
        )
        with core.person():
            core.write_private(storage.record_file("gmail-credentials.json"), {})
        self.start()
        self.admin = self.login()

    def begin(self, provider: str = "gmail") -> tuple[dict[str, str], str]:
        status, body, headers = self.request(
            MAIL + "/oauth/start", {"provider": provider}, self.admin
        )
        self.assertEqual(status, 200, body)
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(str(body["url"])).query))
        return query, self.admin + "; " + headers["Set-Cookie"].split(";")[0]

    def finish(self, provider: str, cookie: str, **params: str) -> str:
        path = f"/api/oauth/{provider}/callback?" + urllib.parse.urlencode(params)
        status, _, headers = self.request(path, cookie=cookie)
        self.assertEqual(status, 302)
        return headers["Location"]

    def saved(self) -> dict[str, Any]:
        with core.person():
            return mailsettings.load()

    def test_access(self) -> None:
        self.assertEqual(self.request(MAIL)[0], 401)
        self.assertEqual(self.request("/api/people/sam/mail", cookie=self.admin)[0], 404)
        self.assertEqual(self.request(MAIL + "/smtp", SMTP, self.admin, csrf=False)[0], 403)
        status, body, _ = self.request(MAIL, cookie=self.admin)
        self.assertEqual(status, 200)
        self.assertFalse(body["connected"])
        self.assertEqual(body["providers"], ["gmail", "graph"])
        self.assertNotIn("instance-secret", json.dumps(body))

    def test_gmail(self) -> None:
        query, cookie = self.begin()
        self.assertEqual(query["code_challenge_method"], "S256")
        self.assertEqual(query["access_type"], "offline")
        self.assertEqual(
            query["redirect_uri"], f"http://127.0.0.1:{self.port}/api/oauth/gmail/callback"
        )
        tokens = {
            "access_token": "access",
            "refresh_token": "refresh",
            "scope": " ".join(mailsetup.GMAIL_SCOPES),
        }
        with (
            mock.patch.object(mailapi, "request", return_value=tokens) as request,
            mock.patch.object(gmail, "Gmail", return_value=mock.Mock(address="john@example.com")),
        ):
            location = self.finish("gmail", cookie, state=query["state"], code="code")
        self.assertEqual(location, "/john?view=settings&mail=connected")
        sent = dict(urllib.parse.parse_qsl(request.call_args.args[3].decode()))
        self.assertEqual(sent["client_secret"], "instance-secret")
        self.assertEqual(mailsetup._challenge(sent["code_verifier"]), query["code_challenge"])  # pyright: ignore[reportPrivateUsage]
        self.assertEqual(self.saved()["transport"], "gmail")
        self.assertTrue(self.saved()["remember"])
        self.assertEqual(
            self.finish("gmail", cookie, state=query["state"], code="code"), "/?mail=expired"
        )

        body = self.request(MAIL, cookie=self.admin)[1]
        self.assertTrue(body["connected"])
        self.assertNotIn("refresh", json.dumps(body))
        self.assertTrue(onboarding.get()["email_locked"])
        with core.person(shared=True):
            self.assertEqual(os.environ["FDB_GMAIL_CLIENT_SECRET"], "instance-secret")

        with mock.patch.object(mailapi, "request", return_value=b"") as request:
            status, body, _ = self.request(MAIL + "/disconnect", {}, self.admin)
        self.assertEqual(status, 200)
        self.assertFalse(body["saved"])
        self.assertEqual(request.call_args.args[1], "/revoke")
        self.assertEqual(self.saved(), {})

    def test_graph(self) -> None:
        query, cookie = self.begin("graph")
        self.assertIn("offline_access", query["scope"])
        tokens = {"access_token": "access", "refresh_token": "refresh"}
        with (
            mock.patch.object(mailapi, "request", return_value=tokens) as request,
            mock.patch.object(
                cloudmail, "Graph", return_value=mock.Mock(address="John@example.com")
            ),
        ):
            location = self.finish("graph", cookie, state=query["state"], code="code")
        self.assertEqual(location, "/john?view=settings&mail=connected")
        self.assertNotIn(b"client_secret", request.call_args.args[3])
        self.assertEqual(self.saved()["tenant"], "common")

    def test_callback_is_bound(self) -> None:
        with mock.patch.object(mailapi, "request") as request:
            query, _ = self.begin()
            self.assertEqual(
                self.finish("gmail", self.admin, state=query["state"], code="c"), "/?mail=expired"
            )
            query, cookie = self.begin()
            self.assertEqual(
                self.finish("graph", cookie, state=query["state"], code="c"), "/?mail=expired"
            )
            query, cookie = self.begin()
            other = self.login() + "; " + cookie.split("; ")[1]
            self.assertEqual(
                self.finish("gmail", other, state=query["state"], code="c"), "/?mail=expired"
            )
            query, cookie = self.begin()
            self.assertEqual(
                self.finish("gmail", cookie, state=query["state"], error="access_denied"),
                "/john?view=settings&mail=denied",
            )
        request.assert_not_called()
        self.assertEqual(self.saved(), {})

    def test_wrong_mailbox_and_scope(self) -> None:
        tokens = {"access_token": "a", "refresh_token": "r"}
        query, cookie = self.begin()
        with (
            mock.patch.object(mailapi, "request", return_value=tokens),
            mock.patch.object(gmail, "Gmail", return_value=mock.Mock(address="x@example.com")),
        ):
            location = self.finish("gmail", cookie, state=query["state"], code="c")
        self.assertTrue(location.endswith("mail=mismatch"))
        query, cookie = self.begin()
        partial = {**tokens, "scope": mailsetup.GMAIL_SCOPES[0]}
        with mock.patch.object(mailapi, "request", return_value=partial):
            location = self.finish("gmail", cookie, state=query["state"], code="c")
        self.assertTrue(location.endswith("mail=scope"))
        self.assertEqual(self.saved(), {})

    def test_callback_base(self) -> None:
        self.assertEqual(mailsetup.callback_base("", "dashboard.example.com"), "")
        self.assertEqual(mailsetup.callback_base("http://dashboard.example.com", ""), "")
        self.assertEqual(
            mailsetup.callback_base("https://dashboard.example.com", ""),
            "https://dashboard.example.com",
        )

    def test_smtp(self) -> None:
        with (
            mock.patch.object(formcheck, "public_addresses", return_value=["192.0.2.1"]),
            mock.patch.object(mailsetup, "_test_smtp") as smtp,
            mock.patch.object(mailsetup, "_test_imap") as imap,
        ):
            status, body, _ = self.request(MAIL + "/smtp", SMTP, self.admin)
            self.assertEqual(status, 200, body)
            self.assertTrue(body["connected"])
            self.assertNotIn("app-password", json.dumps(body))
            smtp.assert_called_once()
            imap.assert_called_once()
            changed = {**SMTP, "smtp_server": "mail.example.com:2525"}
            status, body, _ = self.request(MAIL + "/smtp", changed, self.admin)
            self.assertEqual(status, 200, body)
            self.assertTrue(body["connected"])
        with core.person():
            profile = storage.load()["profile"]
            self.assertEqual(mailsettings.password(profile, "IMAP"), "app-password")
            self.assertEqual(mailsettings.endpoint(profile, "SMTP")["port"], 2525)
        status, _, _ = self.request(MAIL + "/oauth/start", {"provider": "gmail"}, self.admin)
        self.assertEqual(status, 409)

    def test_smtp_refusals(self) -> None:
        for server in ("127.0.0.1", "10.0.0.5", "[::1]:587", "localhost"):
            with self.subTest(server=server):
                status, body, _ = self.request(
                    MAIL + "/smtp", {**SMTP, "smtp_server": server}, self.admin
                )
                self.assertEqual(status, 400)
                self.assertIn("public mail server", body["error"])
        with (
            mock.patch.object(formcheck, "public_addresses", return_value=["192.0.2.1"]),
            mock.patch.object(
                smtplib.SMTP,
                "__init__",
                side_effect=smtplib.SMTPAuthenticationError(535, b"no"),
            ),
        ):
            status, body, _ = self.request(MAIL + "/smtp", SMTP, self.admin)
        self.assertEqual(status, 400)
        self.assertIn("refused", body["error"])
        self.assertEqual(self.saved(), {})
        os.environ["FDB_DASHBOARD_ALLOW_PRIVATE_MAIL"] = "true"
        with (
            mock.patch.object(mailsetup, "_test_smtp"),
            mock.patch.object(mailsetup, "_test_imap"),
        ):
            local = {**SMTP, "smtp_server": "127.0.0.1:1025", "imap_server": "127.0.0.1:1143"}
            self.assertEqual(self.request(MAIL + "/smtp", local, self.admin)[0], 200)

    def test_demo_and_managed(self) -> None:
        with mock.patch.dict(os.environ, {"FDB_DASHBOARD_DEMO": "1"}):
            self.assertEqual(self.request(MAIL, cookie=self.admin)[1]["providers"], [])
            self.assertEqual(self.request(MAIL + "/smtp", SMTP, self.admin)[0], 400)
        with mock.patch.dict(os.environ, {"FDB_SMTP_HOST": "smtp.example.com"}):
            self.assertTrue(self.request(MAIL, cookie=self.admin)[1]["managed"])
            self.assertEqual(self.request(MAIL + "/disconnect", {}, self.admin)[0], 409)

    def test_revoke_failure(self) -> None:
        with mock.patch.object(mailapi, "request", side_effect=errors.Oops("offline")):
            self.assertFalse(mailsetup.revoke("token"))


if __name__ == "__main__":
    unittest.main()
