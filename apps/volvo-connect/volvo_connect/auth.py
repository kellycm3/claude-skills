"""Volvo ID sign-in: OAuth2 authorization-code flow with PKCE, plus token storage.

Two ways to get a token:

* ``login``      - full OAuth2 + PKCE. Needs a *published* app (client_id + secret).
                   Gives a refresh token, so you only sign in again every ~3 months.
* ``set_token``  - paste a test access token from the developer portal
                   ("Test access tokens" > "My Volvo car"). No refresh; it expires
                   in about an hour and you paste a new one.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from .config import AUTH_URL, TOKEN_FILE, TOKEN_URL, Config, write_private


class AuthError(Exception):
    pass


# ---------------------------------------------------------------- PKCE helpers
def make_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]  # 43..128 chars, URL-safe alphabet
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(cfg: Config, state: str, challenge: str) -> str:
    params = {
        "response_type": "code",
        "client_id": cfg.client_id,
        "redirect_uri": cfg.redirect_uri,
        "scope": " ".join(cfg.scopes),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return AUTH_URL + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)


# ---------------------------------------------------------------- token store
def load_tokens() -> dict:
    try:
        return json.loads(TOKEN_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_tokens(tok: dict) -> None:
    write_private(TOKEN_FILE, tok)


def clear_tokens() -> None:
    TOKEN_FILE.unlink(missing_ok=True)


def _store_token_response(resp: dict, previous_refresh: str | None = None) -> dict:
    tok = {
        "access_token": resp["access_token"],
        # Refresh-token rotation is on: always keep the newest one.
        "refresh_token": resp.get("refresh_token") or previous_refresh,
        "expires_at": int(time.time()) + int(resp.get("expires_in", 1800)),
        "source": "oauth",
    }
    save_tokens(tok)
    return tok


def set_test_token(token: str) -> None:
    save_tokens({"access_token": token.strip(), "refresh_token": None,
                 "expires_at": int(time.time()) + 3600, "source": "test-token"})


# ---------------------------------------------------------------- token calls
def _token_request(cfg: Config, form: dict) -> dict:
    if not (cfg.client_id and cfg.client_secret):
        raise AuthError("VOLVO_CLIENT_ID and VOLVO_CLIENT_SECRET are required for sign-in. "
                        "These come from publishing your app on developer.volvocars.com.")
    basic = base64.b64encode(f"{cfg.client_id}:{cfg.client_secret}".encode()).decode()
    req = urllib.request.Request(
        TOKEN_URL,
        data=urllib.parse.urlencode(form).encode(),
        headers={"content-type": "application/x-www-form-urlencoded",
                 "authorization": f"Basic {basic}", "accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        raise AuthError(f"Token endpoint returned {e.code}: {body}") from None


def refresh(cfg: Config, tok: dict) -> dict:
    if not tok.get("refresh_token"):
        raise AuthError("Access token expired and there is no refresh token. "
                        "Run `volvo login` again (or paste a new test token with `volvo token`).")
    resp = _token_request(cfg, {"grant_type": "refresh_token",
                                "refresh_token": tok["refresh_token"]})
    return _store_token_response(resp, tok["refresh_token"])


def get_access_token(cfg: Config) -> str:
    """Return a valid access token, refreshing it if it is about to expire."""
    tok = load_tokens()
    if not tok.get("access_token"):
        raise AuthError("Not signed in. Run `volvo login`, or `volvo token` to paste a test token.")
    if tok.get("expires_at", 0) - 60 < time.time() and tok.get("refresh_token"):
        tok = refresh(cfg, tok)
    return tok["access_token"]


# ---------------------------------------------------------------- interactive login
def login(cfg: Config, open_browser: bool = True, manual: bool = False) -> dict:
    verifier, challenge = make_pkce_pair()
    state = secrets.token_urlsafe(24)
    url = build_authorize_url(cfg, state, challenge)

    redirect = urllib.parse.urlparse(cfg.redirect_uri)
    local = redirect.hostname in ("localhost", "127.0.0.1") and redirect.scheme == "http"

    print("Open this URL to sign in with your Volvo ID:\n\n  " + url + "\n")
    if open_browser:
        webbrowser.open(url)

    if local and not manual:
        query = _wait_for_callback(redirect.hostname, redirect.port or 80, redirect.path)
    else:
        pasted = input("After signing in, paste the full URL you were redirected to:\n> ").strip()
        query = urllib.parse.parse_qs(urllib.parse.urlparse(pasted).query)

    if "error" in query:
        raise AuthError(f"Sign-in failed: {query['error'][0]} {query.get('error_description', [''])[0]}")
    if query.get("state", [None])[0] != state:
        raise AuthError("State mismatch: the callback did not come from this sign-in. Try again.")
    code = query.get("code", [None])[0]
    if not code:
        raise AuthError("No authorization code in the callback URL.")

    resp = _token_request(cfg, {"grant_type": "authorization_code", "code": code,
                                "redirect_uri": cfg.redirect_uri, "code_verifier": verifier})
    return _store_token_response(resp)


def _wait_for_callback(host: str, port: int, path: str, timeout: int = 300) -> dict:
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != path:
                self.send_response(404)
                self.end_headers()
                return
            result.update(urllib.parse.parse_qs(parsed.query))
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h2>Signed in. You can close this tab and return to the terminal.</h2>")

        def log_message(self, *args):  # keep the terminal quiet
            pass

    server = HTTPServer((host, port), Handler)
    server.timeout = 1
    print(f"Waiting for the sign-in callback on {host}:{port}{path} ...")
    deadline = time.time() + timeout
    while not result and time.time() < deadline:
        server.handle_request()
    server.server_close()
    if not result:
        raise AuthError("Timed out waiting for the sign-in callback.")
    return result
