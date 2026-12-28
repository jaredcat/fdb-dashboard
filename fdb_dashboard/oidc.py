"""OpenID Connect sign-in for authentik, Keycloak and other providers."""

import base64
import contextlib
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from typing import Any, cast

import jwt

from . import actions, core

FLOW_COOKIE = "fdb_oidc"
FLOW_SECONDS = 600
SESSION_SECONDS = 12 * 3600
CACHE_SECONDS = 3600
REFRESH_SECONDS = 30
TIMEOUT = 10
LIMIT = 1024 * 1024
LEEWAY = 60
ASYMMETRIC = {
    "RS256": "RSA",
    "RS384": "RSA",
    "RS512": "RSA",
    "PS256": "RSA",
    "PS384": "RSA",
    "PS512": "RSA",
    "ES256": "EC",
    "ES384": "EC",
    "ES512": "EC",
    "EdDSA": "OKP",
}

# A key and the only algorithm it may verify, so a token cannot choose either.
TrustedKey = tuple[jwt.PyJWK | bytes, str]


class SignInError(Exception):
    """A failed sign-in; code is shown to the browser, the message is logged."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Identity:
    user: str
    groups: list[str]
    id_token: str
    back: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _setting(name: str, default: str = "") -> str:
    return os.environ.get(f"FDB_DASHBOARD_OIDC_{name}", "").strip() or default


def _local(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _check_url(url: str, allow_http: bool) -> str:
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    if not host or parsed.username or parsed.password or parsed.fragment:
        raise ValueError(f"Invalid URL: {url}")
    if parsed.scheme == "https" or (parsed.scheme == "http" and (allow_http or _local(host))):
        return url
    raise ValueError(f"Use HTTPS for {url}, or set FDB_DASHBOARD_OIDC_ALLOW_HTTP=true.")


def _with_query(url: str, params: dict[str, str]) -> str:
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    joined = f"{parsed.query}&{query}" if parsed.query else query
    return urllib.parse.urlunsplit(parsed._replace(query=joined))


def _strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in cast("list[object]", value) if isinstance(item, str)]


def _fetch(url: str, form: dict[str, str] | None = None, auth: str = "") -> dict[str, Any]:
    headers = {"Accept": "application/json", "User-Agent": "fdb-dashboard"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if auth:
        headers["Authorization"] = auth
    request = urllib.request.Request(url, data=data, headers=headers)  # noqa: S310 - checked scheme
    try:
        with _opener.open(request, timeout=TIMEOUT) as response:
            raw = cast("bytes", response.read(LIMIT + 1))
    except urllib.error.HTTPError as error:
        error.close()
        code = "unavailable" if error.code >= 500 else "failed"
        raise SignInError(code, f"provider answered HTTP {error.code}") from None
    except (OSError, http.client.HTTPException) as error:
        raise SignInError("unavailable", f"provider unreachable ({type(error).__name__})") from None
    if len(raw) > LIMIT:
        raise SignInError("failed", "provider response too large")
    try:
        body = json.loads(raw)
    except ValueError:
        raise SignInError("failed", "provider response is not JSON") from None
    if not isinstance(body, dict):
        raise SignInError("failed", "provider response is not an object")
    return cast("dict[str, Any]", body)


def _same(left: object, right: str) -> bool:
    return isinstance(left, str) and hmac.compare_digest(left.encode(), right.encode())


class Provider:
    def __init__(self, public: str, slugs: set[str], groups: set[str]) -> None:
        self.allow_http = _setting("ALLOW_HTTP").lower() in ("1", "true", "yes")
        if not public:
            raise ValueError("Set FDB_DASHBOARD_URL for OIDC login.")
        self.public = _check_url(public, self.allow_http)
        parsed = urllib.parse.urlsplit(self.public)
        if parsed.path or parsed.query:
            raise ValueError("FDB_DASHBOARD_URL must be a site root for OIDC login.")
        self.issuer = _setting("ISSUER")
        self.client_id = _setting("CLIENT_ID")
        if not self.issuer or not self.client_id:
            raise ValueError("Set FDB_DASHBOARD_OIDC_ISSUER and FDB_DASHBOARD_OIDC_CLIENT_ID.")
        _check_url(self.issuer, self.allow_http)
        if urllib.parse.urlsplit(self.issuer).query:
            raise ValueError("FDB_DASHBOARD_OIDC_ISSUER cannot have a query string.")
        self.secret = os.environ.get("FDB_DASHBOARD_OIDC_CLIENT_SECRET", "")
        secret_file = _setting("CLIENT_SECRET_FILE")
        if secret_file:
            self.secret = Path(secret_file).read_text(encoding="utf-8").rstrip("\r\n")
        self.name = _setting("NAME", "single sign-on")
        self.username_claim = _setting("USERNAME_CLAIM", "preferred_username")
        self.groups_claim = _setting("GROUPS_CLAIM", "groups")
        self.scopes = _setting("SCOPES").replace(",", " ").split()
        try:
            self.session_seconds = int(_setting("SESSION_SECONDS", str(SESSION_SECONDS)))
        except ValueError:
            self.session_seconds = 0
        if not 60 <= self.session_seconds <= 30 * 86400:
            raise ValueError("FDB_DASHBOARD_OIDC_SESSION_SECONDS must be from 60 to 2592000.")
        self.redirect_uri = f"{self.public}/api/oidc/callback"
        self.slugs = slugs
        self.groups = groups
        self.key = secrets.token_bytes(32)
        self.lock = threading.Lock()
        self._metadata: dict[str, Any] = {}
        self._metadata_at = 0.0
        self._keys: list[TrustedKey] = []
        self._keys_at = 0.0

    def back(self, path: str) -> str:
        """Only a dashboard page, with at most a view and tab, may be returned to."""
        try:
            parsed = urllib.parse.urlsplit(path)
        except ValueError:
            return "/"
        if parsed.scheme or parsed.netloc or not path.startswith("/"):
            return "/"
        slug = parsed.path[1:]
        page = f"/{slug}" if slug in self.slugs else "/"
        query = urllib.parse.parse_qs(parsed.query)
        kept = {
            name: value
            for name in ("view", "tab")
            if (value := query.get(name, [""])[0]).isascii()
            and value.isalpha()
            and len(value) <= 16
        }
        return f"{page}?{urllib.parse.urlencode(kept)}" if kept else page

    def metadata(self) -> dict[str, Any]:
        with self.lock:
            if self._metadata and time.monotonic() - self._metadata_at < CACHE_SECONDS:
                return self._metadata
            found = _fetch(f"{self.issuer.rstrip('/')}/.well-known/openid-configuration")
            issuer = found.get("issuer")
            # authentik's issuer ends in a slash; accept either spelling of the setting.
            if not isinstance(issuer, str) or issuer.rstrip("/") != self.issuer.rstrip("/"):
                raise SignInError("failed", "discovered issuer does not match the configured one")
            for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                self._endpoint(found, name, required=True)
            for name in ("userinfo_endpoint", "end_session_endpoint"):
                self._endpoint(found, name, required=False)
            self._metadata, self._metadata_at = found, time.monotonic()
            return found

    def _endpoint(self, found: dict[str, Any], name: str, required: bool) -> None:
        url = found.get(name)
        if url is None and not required:
            return
        try:
            if not isinstance(url, str):
                raise ValueError(name)
            _check_url(url, self.allow_http)
        except ValueError:
            raise SignInError("failed", f"invalid {name} in discovery") from None

    def _sign(self, body: str) -> str:
        return hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()

    def flow_cookie(self, flow: dict[str, Any] | None = None) -> str:
        value, age = "", 0
        if flow:
            body = actions.encode(json.dumps(flow).encode())
            value, age = f"{body}.{self._sign(body)}", FLOW_SECONDS
        secure = "; Secure" if self.public.startswith("https:") else ""
        return (
            f"{FLOW_COOKIE}={value}; Path=/api/oidc/; HttpOnly; SameSite=Lax; Max-Age={age}{secure}"
        )

    def flow(self, headers: Message) -> dict[str, Any] | None:
        value = core.cookie(headers, FLOW_COOKIE)
        if not value:
            return None
        try:
            body, signature = value.split(".")
            if not _same(signature, self._sign(body)):
                return None
            flow = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except (ValueError, TypeError):
            return None
        return cast("dict[str, Any]", flow) if flow["expires"] > time.time() else None

    def _scope(self, metadata: dict[str, Any]) -> str:
        scopes = list(self.scopes)
        if not scopes:
            scopes = ["openid", "profile", "email"]
            if self.groups and "groups" in _strings(metadata.get("scopes_supported")):
                scopes.append("groups")
        if "openid" not in scopes:
            scopes.insert(0, "openid")
        return " ".join(scopes)

    def start(self, back: str) -> tuple[str, str]:
        """Return the provider's sign-in address and the cookie that remembers this attempt."""
        metadata = self.metadata()
        flow = {
            "state": secrets.token_urlsafe(32),
            "nonce": secrets.token_urlsafe(32),
            "verifier": secrets.token_urlsafe(48),
            "back": self.back(back),
            "expires": int(time.time()) + FLOW_SECONDS,
        }
        challenge = actions.encode(hashlib.sha256(str(flow["verifier"]).encode()).digest())
        url = _with_query(
            metadata["authorization_endpoint"],
            {
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "scope": self._scope(metadata),
                "state": str(flow["state"]),
                "nonce": str(flow["nonce"]),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        return url, self.flow_cookie(flow)

    def finish(self, query: dict[str, str], flow: dict[str, Any] | None) -> Identity:
        if not flow or not _same(query.get("state"), flow["state"]):
            raise SignInError("expired", "missing or mismatched state")
        if "error" in query:
            code = "denied" if query["error"] == "access_denied" else "failed"
            raise SignInError(code, "provider returned an error")
        code = query.get("code")
        if not code:
            raise SignInError("failed", "missing authorization code")
        metadata = self.metadata()
        if "iss" in query and query["iss"] != metadata["issuer"]:
            raise SignInError("failed", "callback issuer mismatch")
        tokens = self._exchange(metadata, code, flow["verifier"])
        id_token = tokens.get("id_token")
        if not isinstance(id_token, str):
            raise SignInError("failed", "missing ID token")
        claims = self._verify(metadata, id_token, flow["nonce"])
        claims = self._complete(metadata, claims, tokens.get("access_token"))
        user = claims.get(self.username_claim)
        if not isinstance(user, str) or not user.strip():
            raise SignInError("failed", f"missing {self.username_claim} claim")
        if self.username_claim == "email" and claims.get("email_verified") is not True:
            raise SignInError("failed", "email address is not verified")
        member = claims.get(self.groups_claim)
        listed = [member] if isinstance(member, str) else _strings(member)
        groups = sorted(self.groups.intersection(listed))
        return Identity(user.strip(), groups, id_token, flow["back"])

    def _exchange(self, metadata: dict[str, Any], code: str, verifier: str) -> dict[str, Any]:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "code_verifier": verifier,
        }
        methods = _strings(metadata.get("token_endpoint_auth_methods_supported"))
        auth = ""
        if not self.secret:
            form["client_id"] = self.client_id
        elif "client_secret_post" in methods and "client_secret_basic" not in methods:
            form["client_id"] = self.client_id
            form["client_secret"] = self.secret
        else:
            pair = (
                f"{urllib.parse.quote_plus(self.client_id)}:{urllib.parse.quote_plus(self.secret)}"
            )
            auth = f"Basic {base64.b64encode(pair.encode()).decode()}"
        return _fetch(metadata["token_endpoint"], form, auth)

    def _signing_keys(self, metadata: dict[str, Any], refresh: bool) -> list[TrustedKey]:
        with self.lock:
            limit = REFRESH_SECONDS if refresh else CACHE_SECONDS
            if not self._keys_at or time.monotonic() - self._keys_at > limit:
                self._load_keys(metadata)
            return self._keys

    def _load_keys(self, metadata: dict[str, Any]) -> None:
        found = _fetch(metadata["jwks_uri"]).get("keys")
        if not isinstance(found, list):
            raise SignInError("failed", "invalid signing key set")
        keys: list[TrustedKey] = []
        for item in cast("list[object]", found):
            if not isinstance(item, dict):
                continue
            key = cast("dict[str, Any]", item)
            if key.get("use", "sig") != "sig":
                continue
            for alg, kind in ASYMMETRIC.items():
                if key.get("kty") != kind or key.get("alg", alg) != alg:
                    continue
                with contextlib.suppress(jwt.PyJWTError, ValueError, TypeError):
                    keys.append((jwt.PyJWK(key, algorithm=alg), alg))
        self._keys, self._keys_at = keys, time.monotonic()

    def _decode(
        self, metadata: dict[str, Any], token: str, keys: list[TrustedKey]
    ) -> dict[str, Any] | None:
        """Return the claims if one of our trusted keys signed the token."""
        for key, alg in keys:
            try:
                return jwt.decode(
                    token,
                    key,
                    algorithms=[alg],
                    audience=self.client_id,
                    issuer=metadata["issuer"],
                    leeway=LEEWAY,
                    options={"require": ["exp", "iat", "iss", "aud", "sub"]},
                )
            except (jwt.InvalidSignatureError, jwt.InvalidAlgorithmError, jwt.InvalidKeyError):
                continue
        return None

    def _verify(self, metadata: dict[str, Any], token: str, nonce: str) -> dict[str, Any]:
        # authentik signs with the client secret when no signing key is chosen.
        shared: list[TrustedKey] = [(self.secret.encode(), "HS256")] if self.secret else []
        try:
            claims = self._decode(metadata, token, shared)
            for refresh in (False, True):
                if claims is None:
                    claims = self._decode(metadata, token, self._signing_keys(metadata, refresh))
        except (jwt.PyJWTError, ValueError, TypeError) as error:
            raise SignInError("failed", f"invalid ID token ({type(error).__name__})") from None
        if claims is None:
            raise SignInError("failed", "ID token is not signed by a trusted key")
        if not _same(claims.get("nonce"), nonce):
            raise SignInError("failed", "nonce mismatch")
        audience = claims["aud"]
        several = isinstance(audience, list) and len(cast("list[object]", audience)) > 1
        if ("azp" in claims or several) and claims.get("azp") != self.client_id:
            raise SignInError("failed", "authorized party mismatch")
        return claims

    def _complete(
        self, metadata: dict[str, Any], claims: dict[str, Any], access: object
    ) -> dict[str, Any]:
        wanted = [self.username_claim]
        if self.username_claim == "email":
            wanted.append("email_verified")
        if self.groups:
            wanted.append(self.groups_claim)
        endpoint = metadata.get("userinfo_endpoint")
        if all(name in claims for name in wanted) or not endpoint or not isinstance(access, str):
            return claims
        info = _fetch(endpoint, auth=f"Bearer {access}")
        if info.get("sub") != claims["sub"]:
            raise SignInError("failed", "userinfo subject mismatch")
        return {**info, **claims}

    def logout_url(self, id_token: str | None) -> str | None:
        try:
            endpoint = self.metadata().get("end_session_endpoint")
        except SignInError:
            return None
        if not endpoint:
            return None
        params = {"client_id": self.client_id, "post_logout_redirect_uri": f"{self.public}/"}
        if id_token:
            params["id_token_hint"] = id_token
        return _with_query(endpoint, params)
