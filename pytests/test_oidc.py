"""OpenID Connect sign-in against a fake provider."""

import base64
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast
from unittest import mock

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from test_dashboard import Base

from fdb_dashboard import actions, config, oidc, server

CLIENT = "dashboard"
SECRET = "client-secret-that-is-long-enough-for-hs256"  # noqa: S105 - test secret
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ENCRYPTION = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Fake(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FakeHandler)
        self.issuer = f"http://127.0.0.1:{self.server_address[1]}/realm/"
        self.metadata: dict[str, Any] = {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.issuer}auth",
            "token_endpoint": f"{self.issuer}token",
            "jwks_uri": f"{self.issuer}jwks",
            "userinfo_endpoint": f"{self.issuer}userinfo",
            "end_session_endpoint": f"{self.issuer}logout",
            "scopes_supported": ["openid", "profile", "email", "groups"],
        }
        self.claims: dict[str, Any] = {"preferred_username": "admin"}
        self.info: dict[str, Any] = {"sub": "user-1"}
        self.request: dict[str, str] = {}
        self.token_form: dict[str, str] = {}
        self.token_auth = ""
        self.alg = "RS256"
        self.key: Any = KEY
        self.kid = "one"
        self.published = KEY
        self.key_fields: dict[str, str] = {"alg": "RS256"}
        self.key_fetches = 0
        self.lookups = 0

    def token(self) -> str:
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": CLIENT,
            "sub": "user-1",
            "iat": now,
            "exp": now + 300,
            "nonce": self.request["nonce"],
            **self.claims,
        }
        return jwt.encode(claims, self.key, algorithm=self.alg, headers={"kid": self.kid})


class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def reply(self, body: object, status: int = 200) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        fake = cast("Fake", self.server)
        if self.path == "/realm/.well-known/openid-configuration":
            self.reply(fake.metadata)
        elif self.path == "/realm/jwks":
            fake.key_fetches += 1
            jwk = RSAAlgorithm.to_jwk(fake.published.public_key(), as_dict=True)
            enc = RSAAlgorithm.to_jwk(ENCRYPTION.public_key(), as_dict=True)
            self.reply(
                {
                    "keys": [
                        {**enc, "kid": "enc", "use": "enc"},
                        {**jwk, "kid": "one", "use": "sig", **fake.key_fields},
                    ]
                }
            )
        elif self.path == "/realm/userinfo":
            fake.lookups += 1
            ok = self.headers.get("Authorization") == "Bearer access"
            self.reply(fake.info if ok else {}, 200 if ok else 401)
        else:
            self.reply({}, 404)

    def do_POST(self) -> None:
        fake = cast("Fake", self.server)
        length = int(self.headers["Content-Length"])
        form = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode()))
        fake.token_form = form
        fake.token_auth = self.headers.get("Authorization", "")
        digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        if (
            form.get("code") != "good"
            or challenge != fake.request["code_challenge"]
            or form.get("redirect_uri") != fake.request["redirect_uri"]
        ):
            self.reply({"error": "invalid_grant"}, 400)
            return
        self.reply({"id_token": fake.token(), "access_token": "access"})


def query(url: str) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


class Oidc(Base):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch("builtins.print"))
        self.fake = Fake()
        threading.Thread(target=self.fake.serve_forever, daemon=True).start()
        self.addCleanup(self.fake.server_close)
        self.addCleanup(self.fake.shutdown)
        os.environ.update(
            FDB_DASHBOARD_AUTH="oidc",
            FDB_DASHBOARD_URL="http://localhost:8081",
            FDB_DASHBOARD_OIDC_ISSUER=self.fake.issuer.rstrip("/"),
            FDB_DASHBOARD_OIDC_CLIENT_ID=CLIENT,
            FDB_DASHBOARD_OIDC_CLIENT_SECRET=SECRET,
            FDB_DASHBOARD_OIDC_NAME="Example",
        )

    def begin(self, back: str = "/john") -> str:
        status, _, headers = self.request(f"/api/oidc/login?next={urllib.parse.quote(back)}")
        self.assertEqual(status, 302)
        location = headers["Location"]
        self.assertTrue(location.startswith(f"{self.fake.issuer}auth?"), location)
        self.fake.request = query(location)
        cookie = headers["Set-Cookie"]
        self.assertIn("Path=/api/oidc/", cookie)
        return cookie.split(";")[0]

    def finish(self, cookie: str, **changes: str) -> tuple[str, str]:
        params = {"code": "good", "state": self.fake.request["state"], **changes}
        status, _, headers = self.request(
            f"/api/oidc/callback?{urllib.parse.urlencode(params)}", cookie=cookie
        )
        self.assertEqual(status, 302)
        cookies = [c.split(";")[0] for c in headers.get_all("Set-Cookie") or []]
        self.assertIn("fdb_oidc=", cookies)
        session = next((c for c in cookies if c.startswith("fdb_session=")), "")
        return headers["Location"], session

    def sign_in(self) -> str:
        location, session = self.finish(self.begin())
        self.assertEqual(location, "/john")
        self.assertTrue(session)
        return session

    def rejected(self, code: str = "failed") -> None:
        location, session = self.finish(self.begin())
        self.assertEqual((location, session), (f"/john?auth_error={code}", ""))

    def test_login_and_logout(self) -> None:
        self.start()
        before = self.request("/api/session")[1]
        self.assertEqual(
            (before["mode"], before["provider"], before["user"]), ("oidc", "Example", None)
        )
        self.assertEqual(self.request("/api/login", {"username": "admin", "password": "x"})[0], 401)
        session = self.sign_in()
        self.assertEqual(self.fake.request["code_challenge_method"], "S256")
        self.assertEqual(self.fake.request["scope"], "openid profile email")
        self.assertEqual(
            self.fake.request["redirect_uri"], "http://localhost:8081/api/oidc/callback"
        )
        basic = base64.b64encode(f"{CLIENT}:{SECRET}".encode()).decode()
        self.assertEqual(self.fake.token_auth, f"Basic {basic}")
        self.assertEqual(self.fake.lookups, 0)
        self.assertEqual(self.request("/api/people/john", cookie=session)[0], 200)
        self.assertEqual(self.request("/api/people/sam", cookie=session)[0], 404)
        status, body, headers = self.request("/api/logout", {}, session)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        target = query(body["redirect"])
        self.assertEqual(target["client_id"], CLIENT)
        self.assertEqual(target["post_logout_redirect_uri"], "http://localhost:8081/")
        self.assertIn("id_token_hint", target)
        self.assertEqual(self.request("/api/people/john", cookie=session)[0], 401)
        self.assertEqual(self.request("/api/logout", {}, session)[1], {"ok": True})

    def test_callback_checks(self) -> None:
        self.start()
        cookie = self.begin()
        self.assertEqual(self.finish(cookie, state="wrong"), ("/john?auth_error=expired", ""))
        self.assertEqual(self.finish(""), ("/?auth_error=expired", ""))
        self.assertEqual(self.finish(cookie + "0"), ("/?auth_error=expired", ""))
        self.assertEqual(
            self.finish(cookie, error="access_denied"), ("/john?auth_error=denied", "")
        )
        self.assertEqual(self.finish(cookie, code="bad"), ("/john?auth_error=failed", ""))
        self.assertEqual(
            self.finish(cookie, iss="https://elsewhere.example.com"),
            ("/john?auth_error=failed", ""),
        )
        as_session = cookie.replace("fdb_oidc=", "fdb_session=")
        self.assertEqual(self.request("/api/people/john", cookie=as_session)[0], 401)

    def test_return_path(self) -> None:
        self.start()
        for back, expected in (
            ("/john?tab=waiting", "/john?tab=waiting"),
            ("//elsewhere.example.com", "/"),
            ("https://elsewhere.example.com/john", "/"),
            ("/unknown", "/"),
            ("//[", "/"),
        ):
            self.assertEqual(self.finish(self.begin(back))[0], expected)

    def test_token_checks(self) -> None:
        self.start()
        now = int(time.time())
        for claims in (
            {"nonce": "wrong"},
            {"aud": "someone-else"},
            {"aud": [CLIENT, "someone-else"]},
            {"azp": "someone-else"},
            {"iss": "https://elsewhere.example.com"},
            {"exp": now - 3600},
            {"preferred_username": ""},
        ):
            with self.subTest(claims=claims):
                self.fake.claims = {"preferred_username": "admin", **claims}
                self.rejected()
        self.fake.claims = {"preferred_username": "admin"}
        self.fake.key = OTHER
        self.rejected()
        self.fake.key, self.fake.kid = ENCRYPTION, "enc"
        self.rejected()

    def confused(self, genuine: Callable[[], str]) -> Callable[[], str]:
        """Sign with the public key as an HMAC secret. PyJWT refuses to, so do it by hand."""
        public = KEY.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )

        def token() -> str:
            header = actions.encode(json.dumps({"alg": "HS256", "kid": "one"}).encode())
            body = f"{header}.{genuine().split('.')[1]}"
            return f"{body}.{actions.encode(hmac.digest(public, body.encode(), 'sha256'))}"

        return token

    def test_algorithm_is_bound_to_key(self) -> None:
        self.start()
        self.fake.alg = "RS512"
        self.rejected()
        self.fake.alg, self.fake.key = "none", None
        self.rejected()
        self.fake.alg, self.fake.key = "RS256", KEY
        with mock.patch.object(self.fake, "token", self.confused(self.fake.token)):
            self.rejected()
        self.fake.alg, self.fake.key, self.fake.key_fields = "RS512", KEY, {}
        self.start()
        self.sign_in()

    def test_key_rotation(self) -> None:
        provider = oidc.Provider("http://localhost:8081", {"john"}, set())
        self.fake.request = {"nonce": "n"}
        metadata = provider.metadata()
        provider._verify(metadata, self.fake.token(), "n")  # pyright: ignore[reportPrivateUsage]
        self.fake.key = self.fake.published = OTHER
        token = self.fake.token()
        with self.assertRaises(oidc.SignInError):
            provider._verify(metadata, token, "n")  # pyright: ignore[reportPrivateUsage]
        self.assertEqual(self.fake.key_fetches, 1)
        provider._keys_at -= oidc.REFRESH_SECONDS + 1  # pyright: ignore[reportPrivateUsage]
        provider._verify(metadata, self.fake.token(), "n")  # pyright: ignore[reportPrivateUsage]
        self.assertEqual(self.fake.key_fetches, 2)

    def test_hs256(self) -> None:
        self.fake.alg, self.fake.key = "HS256", SECRET
        self.start()
        self.sign_in()
        self.fake.key = "another-secret-that-is-also-long-enough"
        self.rejected()

    def test_client_auth(self) -> None:
        self.fake.metadata["token_endpoint_auth_methods_supported"] = ["client_secret_post"]
        self.start()
        self.sign_in()
        self.assertEqual(self.fake.token_form["client_secret"], SECRET)
        self.assertEqual(self.fake.token_auth, "")
        del os.environ["FDB_DASHBOARD_OIDC_CLIENT_SECRET"]
        self.start()
        self.sign_in()
        self.assertEqual(self.fake.token_form["client_id"], CLIENT)
        self.assertNotIn("client_secret", self.fake.token_form)
        self.fake.alg, self.fake.key = "HS256", SECRET
        self.rejected()

    def test_userinfo_and_groups(self) -> None:
        self.people["sam"] = {"home": self.people["sam"]["home"], "groups": ["family"]}
        os.environ["FDB_DASHBOARD_PEOPLE"] = json.dumps(self.people)
        self.assertEqual(config.people()["sam"]["users"], [])
        self.fake.claims = {}
        self.fake.info = {
            "sub": "user-1",
            "preferred_username": "alex",
            "groups": ["family", "unrelated"],
        }
        self.start()
        session = self.sign_in()
        self.assertEqual(self.fake.request["scope"], "openid profile email groups")
        body = session.split("=")[1].split(".")[0]
        stored = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        self.assertEqual(stored["groups"], ["family"])
        people = self.request("/api/session", cookie=session)[1]["people"]
        self.assertEqual([p["slug"] for p in people], ["sam"])
        self.assertEqual(self.request("/api/people/sam", cookie=session)[0], 200)
        self.assertEqual(self.request("/api/people/john", cookie=session)[0], 404)
        self.fake.info["sub"] = "user-2"
        self.rejected()

    def test_email_claim(self) -> None:
        os.environ["FDB_DASHBOARD_OIDC_USERNAME_CLAIM"] = "email"
        self.start()
        self.fake.claims = {"email": "admin", "email_verified": False}
        self.rejected()
        self.fake.claims["email_verified"] = True
        self.sign_in()

    def test_discovery(self) -> None:
        self.fake.metadata["issuer"] = "https://elsewhere.example.com"
        self.start()
        status, _, headers = self.request("/api/oidc/login?next=/john")
        self.assertEqual((status, headers["Location"]), (302, "/john?auth_error=failed"))
        os.environ["FDB_DASHBOARD_OIDC_ISSUER"] = "http://127.0.0.1:1"
        self.start()
        status, _, headers = self.request("/api/oidc/login")
        self.assertEqual((status, headers["Location"]), (302, "/?auth_error=unavailable"))

    def test_config(self) -> None:
        people = config.people()
        for name, value in (
            ("FDB_DASHBOARD_URL", ""),
            ("FDB_DASHBOARD_URL", "http://dashboard.example.com"),
            ("FDB_DASHBOARD_OIDC_ISSUER", "http://auth.example.com"),
            ("FDB_DASHBOARD_OIDC_ISSUER", ""),
            ("FDB_DASHBOARD_OIDC_CLIENT_ID", ""),
            ("FDB_DASHBOARD_OIDC_SESSION_SECONDS", "soon"),
        ):
            with (
                self.subTest(name=name, value=value),
                mock.patch.dict(os.environ, {name: value}),
                self.assertRaises(ValueError),
            ):
                server.Auth(people)
        os.environ["FDB_DASHBOARD_URL"] = "http://dashboard.example.com"
        os.environ["FDB_DASHBOARD_OIDC_ALLOW_HTTP"] = "true"
        server.Auth(people)
        for users in (["*"], []):
            people["john"]["users"] = users
            with self.assertRaisesRegex(ValueError, "explicit users or groups"):
                server.Auth(people)

    def test_proxy_groups(self) -> None:
        self.people["sam"] = {"home": self.people["sam"]["home"], "groups": ["family"]}
        os.environ.update(
            FDB_DASHBOARD_PEOPLE=json.dumps(self.people),
            FDB_DASHBOARD_AUTH="proxy",
            FDB_DASHBOARD_TRUSTED_PROXIES="127.0.0.1/32",
            FDB_DASHBOARD_PROXY_GROUPS_HEADER="X-authentik-groups",
        )
        self.start()
        for value, status in (("staff|family", 200), ("staff, family", 200), ("staff", 404)):
            headers = {"X-authentik-username": "alex", "X-authentik-groups": value}
            self.assertEqual(self.request("/api/people/sam", headers=headers)[0], status)
        self.assertEqual(
            self.request("/api/people/sam", headers={"X-authentik-groups": "family"})[0], 401
        )
