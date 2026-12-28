"""Connecting and disconnecting a person's mailbox from the browser."""

import base64
import hashlib
import hmac
import imaplib
import json
import os
import re
import secrets
import smtplib
import socket
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, cast

from fuck_data_brokers import (
    cloudmail,
    errors,
    formcheck,
    gmail,
    mailapi,
    mailsettings,
    storage,
    vault,
)

from . import config, core, demo, digest, mailbox
from .core import Unavailable

FLOW_SECONDS = 600
FLOW_COOKIE = "fdb_mail_flow"
MOST_FLOWS = 100
WAIT = 20
GMAIL_SCOPES = (
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
)
GRAPH_SCOPE = "User.Read Mail.Send Mail.Read offline_access"
NAMES = {"gmail": "Gmail", "graph": "Microsoft", "smtp": "SMTP and IMAP"}
OVERRIDES = (
    "FDB_MAIL_CA_FILE",
    "FDB_GMAIL_ACCESS_TOKEN",
    "FDB_GRAPH_ACCESS_TOKEN",
    *(
        f"FDB_{protocol}_{key}"
        for protocol in ("SMTP", "IMAP")
        for key in ("HOST", "PORT", "USER", "PASS", "SECURITY", "SSL")
    ),
)
SMTP_FIELDS = (
    "smtp_server",
    "smtp_security",
    "imap_server",
    "imap_security",
    "username",
    "password",
    "imap_password",
)
TENANT = re.compile(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*")


@dataclass(frozen=True)
class Client:
    provider: str
    client_id: str
    secret: str = ""
    tenant: str = ""


@dataclass(frozen=True)
class Flow:
    provider: str
    slug: str
    owner: str
    browser: str
    email: str
    verifier: str
    redirect: str
    client_id: str
    expires: float


class FlowError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def clients() -> dict[str, Client]:
    found: dict[str, Client] = {}
    gmail_id, secret = core.gmail_client()
    if gmail_id and secret:
        found["gmail"] = Client("gmail", gmail_id, secret=secret)
    graph_id = os.environ.get("FDB_GRAPH_CLIENT_ID", "").strip()
    tenant = os.environ.get("FDB_GRAPH_TENANT", "").strip()
    if not graph_id:
        stored = config.oauth_client("graph")
        graph_id, tenant = stored.get("client_id", ""), stored.get("tenant", "")
    tenant = tenant or "common"
    if graph_id and TENANT.fullmatch(tenant):
        found["graph"] = Client("graph", graph_id, tenant=tenant)
    return found


def callback_base(public: str, host: str) -> str:
    """Where providers may send people back: the public URL, or this computer."""
    if public:
        parsed = urllib.parse.urlsplit(public)
        local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if parsed.scheme == "https" or (parsed.scheme == "http" and local):
            return f"{parsed.scheme}://{parsed.netloc}"
        return ""
    if re.fullmatch(r"(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?", host):
        return "http://" + host
    return ""


def _managed() -> bool:
    return any(os.environ.get(name) for name in OVERRIDES)


def _profile() -> dict[str, Any]:
    profile = storage.load().get("profile")
    if not profile:
        raise Unavailable("This profile has not been set up.", 404)
    return cast("dict[str, Any]", profile)


def _saved() -> tuple[dict[str, Any], bool]:
    try:
        return mailsettings.load(), False
    except errors.Oops:
        return {}, True


def _credential(settings: dict[str, Any]) -> str:
    if not settings.get("remember"):
        return ""
    try:
        return vault.access(settings) or ""
    except errors.Oops:
        return ""


def _host(value: str) -> str:
    return f"[{value}]" if ":" in value else value


def _defaults(profile: dict[str, Any], settings: dict[str, Any]) -> dict[str, str]:
    email: str = profile["email"]
    known = mailsettings.FREE_MAIL.get(email.rsplit("@", 1)[-1].lower(), "")
    if known == mailsettings.FREE_MAIL["outlook.com"]:
        known = ""
    smtp: dict[str, str] = settings.get("SMTP") or {}
    imap: dict[str, str] = settings.get("IMAP") or {}
    return {
        "smtp_server": smtp.get("server") or known,
        "smtp_security": smtp.get("security") or "starttls",
        "imap_server": imap.get("server") or mailsettings.reading_server(known),
        "imap_security": imap.get("security") or "ssl",
        "username": smtp.get("user") or email,
    }


def status(base: str) -> dict[str, Any]:
    with core.person():
        profile = _profile()
        settings, broken = _saved()
        managed = _managed()
        transport = str(settings.get("transport") or "")
        connected = bool(transport) and bool(_credential(settings))
        if managed:
            try:
                connected = mailbox.ready_to_send(profile)
            except errors.Oops:
                connected = False
            transport = transport or "smtp"
        problem = ""
        if broken:
            problem = "The saved mailbox settings could not be read. Disconnect to clear them."
        elif settings and settings["email"].lower() != profile["email"].lower():
            problem = "The saved mailbox belongs to another address. Disconnect it."
            connected = False
        elif settings and not connected and not managed:
            problem = "This mailbox needs to be connected again."
        return {
            "transport": transport,
            "label": NAMES.get(transport, ""),
            "email": profile["email"],
            "connected": connected,
            "saved": bool(settings) or broken,
            "managed": managed,
            "problem": problem,
            "providers": [] if demo.active() or managed or not base else list(clients()),
            "needs_url": not base and bool(clients()),
            "smtp": _defaults(profile, settings),
        }


def _writable() -> None:
    if demo.active():
        raise Unavailable("The demo does not connect mailboxes.", 400)
    if _managed():
        raise Unavailable("This mailbox is configured by the server.", 409)


def _store(settings: dict[str, Any], credential: str) -> None:
    try:
        mailsettings.save(settings, credential)
    except errors.Oops:
        raise Unavailable("The mailbox sign-in could not be saved on the server.", 500) from None
    data = digest.load()
    if data.pop("scan_error", None) is not None:
        digest.save(data)


def _form(host: str, path: str, fields: dict[str, str]) -> dict[str, Any]:
    return mailapi.request(
        host,
        path,
        {"Content-Type": "application/x-www-form-urlencoded"},
        urllib.parse.urlencode(fields).encode(),
    )


def _challenge(verifier: str) -> str:
    digest_ = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest_).decode().rstrip("=")


class Flows:
    """Pending provider sign-ins, each usable once by the browser that began it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._flows: dict[str, Flow] = {}

    def add(self, flow: Flow) -> str:
        state = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            self._flows = {
                key: value
                for key, value in self._flows.items()
                if value.expires > now and (value.owner, value.slug) != (flow.owner, flow.slug)
            }
            if len(self._flows) >= MOST_FLOWS:
                raise Unavailable("Too many sign-ins are in progress. Try again shortly.", 429)
            self._flows[state] = flow
        return state

    def take(self, state: str) -> Flow | None:
        with self._lock:
            flow = self._flows.pop(state, None)
        return flow if flow and flow.expires > time.time() else None


def flow_cookie(value: str, secure: bool) -> str:
    age = FLOW_SECONDS if value else 0
    flag = "; Secure" if secure else ""
    return f"{FLOW_COOKIE}={value}; Path=/api/oauth/; HttpOnly; SameSite=Lax; Max-Age={age}{flag}"


def start(flows: Flows, slug: str, owner: str, base: str, body: dict[str, Any]) -> tuple[str, str]:
    """The provider's sign-in address and the value of the cookie that binds this browser."""
    provider = body.get("provider")
    if set(body) != {"provider"} or provider not in ("gmail", "graph"):
        raise Unavailable("Invalid request.", 400)
    with core.person():
        _writable()
        profile = _profile()
        client = clients().get(provider)
        if not client:
            raise Unavailable(f"{NAMES[provider]} sign-in is not set up on this server.", 400)
        if not base:
            raise Unavailable("Set FDB_DASHBOARD_URL to an HTTPS address first.", 400)
        settings, broken = _saved()
        if broken or (settings and settings.get("transport") != provider):
            raise Unavailable("Disconnect the current mailbox first.", 409)
    flow = Flow(
        provider=provider,
        slug=slug,
        owner=owner,
        browser=secrets.token_urlsafe(32),
        email=profile["email"],
        verifier=secrets.token_urlsafe(48),
        redirect=f"{base}/api/oauth/{provider}/callback",
        client_id=client.client_id,
        expires=time.time() + FLOW_SECONDS,
    )
    params = {
        "client_id": client.client_id,
        "redirect_uri": flow.redirect,
        "response_type": "code",
        "state": flows.add(flow),
        "code_challenge": _challenge(flow.verifier),
        "code_challenge_method": "S256",
        "login_hint": flow.email,
    }
    if provider == "gmail":
        url = "https://accounts.google.com/o/oauth2/v2/auth"
        params.update(scope=" ".join(GMAIL_SCOPES), access_type="offline", prompt="consent")
    else:
        url = f"https://login.microsoftonline.com/{client.tenant}/oauth2/v2.0/authorize"
        params.update(scope=GRAPH_SCOPE, response_mode="query", prompt="select_account")
    return url + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote), flow.browser


def bound(flow: Flow, provider: str, owner: str, browser: str) -> bool:
    return (
        flow.provider == provider
        and hmac.compare_digest(flow.owner.encode(), owner.encode())
        and hmac.compare_digest(flow.browser.encode(), browser.encode())
    )


def _tokens(client: Client, provider: str, fields: dict[str, str]) -> tuple[dict[str, Any], Any]:
    """The provider's tokens and the mailbox client they sign in to."""
    if provider != "gmail":
        fields["scope"] = GRAPH_SCOPE
        tokens = _form("login.microsoftonline.com", f"/{client.tenant}/oauth2/v2.0/token", fields)
        return tokens, cloudmail.Graph
    fields["client_secret"] = client.secret
    tokens = _form("oauth2.googleapis.com", "/token", fields)
    granted = tokens.get("scope")
    if isinstance(granted, str) and not set(GMAIL_SCOPES) <= set(granted.split()):
        raise FlowError("scope")
    return tokens, gmail.Gmail


def exchange(flow: Flow, query: dict[str, str]) -> str:
    """Swap the provider's code for a refresh token after checking the mailbox."""
    if query.get("error"):
        raise FlowError("denied" if query["error"] == "access_denied" else "failed")
    code = query.get("code", "")
    client = clients().get(flow.provider)
    if not code or not client or client.client_id != flow.client_id:
        raise FlowError("failed")
    fields = {
        "client_id": client.client_id,
        "code": code,
        "code_verifier": flow.verifier,
        "redirect_uri": flow.redirect,
        "grant_type": "authorization_code",
    }
    try:
        tokens, kind = _tokens(client, flow.provider, fields)
        access, refresh = tokens.get("access_token"), tokens.get("refresh_token")
        if not isinstance(access, str) or not access:
            raise FlowError("failed")
        if not isinstance(refresh, str) or not refresh:
            raise FlowError("scope")
        address = kind(access).address
    except errors.Oops:
        raise FlowError("failed") from None
    try:
        cloudmail.verify_mailbox(address, flow.email)
    except errors.Oops:
        raise FlowError("mismatch") from None
    return refresh


def finish(flow: Flow, refresh: str) -> None:
    with core.person():
        _writable()
        profile = _profile()
        client = clients().get(flow.provider)
        if profile["email"] != flow.email or not client or client.client_id != flow.client_id:
            raise FlowError("expired")
        settings, broken = _saved()
        if broken or (settings and settings.get("transport") != flow.provider):
            raise FlowError("failed")
        saved: dict[str, Any] = {
            "transport": flow.provider,
            "email": flow.email,
            "client_id": client.client_id,
        }
        if flow.provider == "graph":
            saved["tenant"] = client.tenant
        credentials = core.read_credentials()
        if flow.provider == "gmail" and credentials.get("client_id") == client.client_id:
            credentials.pop("client_secret", None)
            credentials.pop("client_id", None)
            core.write_private(storage.record_file("gmail-credentials.json"), credentials)
        _store(saved, refresh)


def _check_host(options: dict[str, Any], protocol: str) -> list[str]:
    host, port = options["host"], options["port"]
    if os.environ.get("FDB_DASHBOARD_ALLOW_PRIVATE_MAIL", "").lower() == "true":
        return [host]
    try:
        return formcheck.public_addresses(host, port)
    except socket.gaierror:
        raise Unavailable(f"The {protocol} server {host} could not be found.", 400) from None
    except (OSError, ValueError):
        raise Unavailable(
            f"The {protocol} server must be a public mail server. "
            "Private and local addresses are not allowed.",
            400,
        ) from None


def _socket(addresses: list[str], port: int) -> socket.socket:
    problem: OSError = OSError("No address.")
    for address in addresses:
        try:
            return socket.create_connection((address, port), WAIT)
        except OSError as error:
            problem = error
    raise problem


def _test_smtp(options: dict[str, Any], addresses: list[str], password: str) -> None:
    context = mailsettings.context(options)
    host, port = options["host"], options["port"]

    class Plain(smtplib.SMTP):
        def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
            return _socket(addresses, port)

    class Implicit(smtplib.SMTP_SSL):
        def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
            return context.wrap_socket(_socket(addresses, port), server_hostname=host)

    kind = Implicit if options["implicit"] else Plain
    try:
        with kind(host, port, local_hostname="localhost", timeout=WAIT) as server:
            if not options["implicit"]:
                server.starttls(context=context)
            server.login(options["user"], password)
    except smtplib.SMTPAuthenticationError:
        raise Unavailable("The SMTP server refused the username or password.", 400) from None
    except ssl.SSLCertVerificationError:
        raise Unavailable("The SMTP server's certificate could not be verified.", 400) from None
    except (OSError, smtplib.SMTPException, UnicodeError):
        raise Unavailable(
            "Could not sign in to the SMTP server. Check the server, port and security.", 400
        ) from None


def _test_imap(options: dict[str, Any], addresses: list[str], password: str) -> None:
    context = mailsettings.context(options)
    host, port = options["host"], options["port"]

    class Plain(imaplib.IMAP4):
        def _create_socket(self, timeout: float | None) -> socket.socket:
            return _socket(addresses, self.port)

    class Implicit(imaplib.IMAP4_SSL):
        def _create_socket(self, timeout: float | None) -> socket.socket:
            return context.wrap_socket(_socket(addresses, self.port), server_hostname=self.host)

    try:
        with (Implicit if options["implicit"] else Plain)(host, port, timeout=WAIT) as box:
            if not options["implicit"]:
                box.starttls(ssl_context=context)
            box.login(options["user"], password)
    except imaplib.IMAP4.abort:
        raise Unavailable(
            "The IMAP server closed the connection. Check the server, port and security.", 400
        ) from None
    except imaplib.IMAP4.error:
        raise Unavailable(
            "The IMAP server refused the sign-in. Check the password and that IMAP is on.", 400
        ) from None
    except ssl.SSLCertVerificationError:
        raise Unavailable("The IMAP server's certificate could not be verified.", 400) from None
    except (OSError, UnicodeError):
        raise Unavailable(
            "Could not reach the IMAP server. Check the server, port and security.", 400
        ) from None


def check_smtp(body: dict[str, Any]) -> dict[str, str]:
    if set(body) - set(SMTP_FIELDS):
        raise Unavailable("Invalid request.", 400)
    values: dict[str, str] = {}
    for key in SMTP_FIELDS:
        value = body.get(key, "")
        if not isinstance(value, str) or len(value) > 500 or re.search(r"[\r\n\0]", value):
            raise Unavailable("Invalid request.", 400)
        values[key] = value if key.endswith("password") else value.strip()
    for protocol in ("smtp", "imap"):
        if not values[f"{protocol}_server"]:
            raise Unavailable(f"Enter the {protocol.upper()} server.", 400)
        if values[f"{protocol}_security"] not in ("ssl", "starttls"):
            raise Unavailable(f"Choose the {protocol.upper()} security.", 400)
    if not values["username"] or not values["password"]:
        raise Unavailable("Enter the username and app password.", 400)
    return values


def prepare_smtp(values: dict[str, str]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    with core.person():
        _writable()
        profile = _profile()
        saved, broken = _saved()
        if broken or (saved and saved.get("transport") != "smtp"):
            raise Unavailable("Disconnect the current mailbox first.", 409)
        settings: dict[str, Any] = {"email": profile["email"], "transport": "smtp"}
        options: dict[str, dict[str, Any]] = {}
        for protocol in ("SMTP", "IMAP"):
            key = protocol.lower()
            try:
                host, port = mailsettings.server(values[f"{key}_server"], protocol)
                settings[protocol] = {
                    "server": _host(host) + (f":{port}" if port else ""),
                    "security": values[f"{key}_security"],
                    "user": values["username"],
                }
                options[protocol] = mailsettings.endpoint(profile, protocol, settings, {})
            except errors.Oops as problem:
                raise Unavailable(str(problem), 400) from None
        if options["SMTP"]["host"] == mailsettings.FREE_MAIL["outlook.com"]:
            raise Unavailable(
                "Outlook and Hotmail do not accept app passwords. Use Microsoft sign-in.", 400
            )
        return settings, options


def test_smtp(options: dict[str, dict[str, Any]], values: dict[str, str]) -> str:
    smtp = _check_host(options["SMTP"], "SMTP")
    imap = _check_host(options["IMAP"], "IMAP")
    reading = values["imap_password"] or values["password"]
    _test_smtp(options["SMTP"], smtp, values["password"])
    _test_imap(options["IMAP"], imap, reading)
    return json.dumps({"SMTP": values["password"], "IMAP": reading})


def save_smtp(settings: dict[str, Any], credential: str, base: str) -> dict[str, Any]:
    with core.person():
        _writable()
        if _profile()["email"] != settings["email"]:
            raise Unavailable("The profile's email changed. Try again.", 409)
        saved, broken = _saved()
        if broken or (saved and saved.get("transport") != "smtp"):
            raise Unavailable("Disconnect the current mailbox first.", 409)
        _store(settings, credential)
        return {**status(base), "message": "Mailbox connected."}


def disconnect() -> str:
    """Forget the saved mailbox and return a Google token to revoke, if any."""
    with core.person():
        _writable()
        _profile()
        settings, broken = _saved()
        if broken:
            storage.record_file("mail.json").unlink(missing_ok=True)
            credentials = core.read_credentials()
            if credentials.pop("refresh_token", None) is not None:
                credentials.pop("account", None)
                core.write_private(storage.record_file("gmail-credentials.json"), credentials)
            return ""
        token = _credential(settings) if settings.get("transport") == "gmail" else ""
        try:
            mailsettings.save({})
        except errors.Oops:
            raise Unavailable("The saved mailbox sign-in could not be removed.", 500) from None
        data = digest.load()
        if data.pop("scan_error", None) is not None:
            digest.save(data)
        return token


def revoke(token: str) -> bool:
    if not token:
        return True
    try:
        mailapi.request(
            "oauth2.googleapis.com",
            "/revoke",
            {"Content-Type": "application/x-www-form-urlencoded"},
            urllib.parse.urlencode({"token": token}).encode(),
            raw=True,
        )
    except errors.Oops:
        return False
    return True
