"""Thin client for the Volvo Connected Vehicle API v2 and Location API v1.

Endpoint list, headers and scopes were taken from the OpenAPI spec published at
developer.volvocars.com (Connected Vehicle v2, Location v1).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Callable

from .config import CONNECTED_VEHICLE_BASE, LOCATION_BASE

# Status endpoints for a fuel car -> required scope (used in error messages).
STATUS_ENDPOINTS = {
    "details": ("", "conve:vehicle_relation"),
    "doors": ("/doors", "conve:doors_status conve:lock_status"),
    "windows": ("/windows", "conve:windows_status"),
    "engine_status": ("/engine-status", "conve:engine_status"),
    "engine": ("/engine", "conve:diagnostics_engine_status"),
    "fuel": ("/fuel", "conve:fuel_status"),
    "odometer": ("/odometer", "conve:odometer_status"),
    "statistics": ("/statistics", "conve:trip_statistics"),
    "tyres": ("/tyres", "conve:tyre_status"),
    "warnings": ("/warnings", "conve:warnings"),
    "diagnostics": ("/diagnostics", "conve:diagnostics_workshop"),
    "brakes": ("/brakes", "conve:brake_status"),
    "command_accessibility": ("/command-accessibility", "conve:command_accessibility"),
}

COMMANDS = {
    "lock": "lock",
    "lock-reduced-guard": "lock-reduced-guard",
    "unlock": "unlock",
    "climate-start": "climatization-start",
    "climate-stop": "climatization-stop",
    "engine-start": "engine-start",
    "engine-stop": "engine-stop",
    "honk": "honk",
    "flash": "flash",
    "honk-flash": "honk-flash",
}

# Commands with physical/security consequences. The CLI and dashboard ask first.
SENSITIVE_COMMANDS = {"unlock", "engine-start"}

# invokeStatus values that mean "the car accepted it / is doing it".
OK_INVOKE = {"COMPLETED", "DELIVERED", "SUCCESS", "SENT", "RUNNING", "WAITING"}


class VolvoAPIError(Exception):
    def __init__(self, status: int, message: str, path: str = ""):
        super().__init__(f"HTTP {status} on {path}: {message}")
        self.status = status
        self.path = path
        self.message = message


class VolvoClient:
    def __init__(self, api_key: str, token_provider: Callable[[], str], timeout: int = 30):
        if not api_key:
            raise ValueError("VOLVO_VCC_API_KEY is not set (find it under 'Your API applications' "
                             "on developer.volvocars.com).")
        self.api_key = api_key
        self.token_provider = token_provider
        self.timeout = timeout

    # ------------------------------------------------------------ transport
    def _request(self, method: str, url: str, body: dict | None = None, _retried: bool = False):
        headers = {
            "accept": "application/json",
            "authorization": f"Bearer {self.token_provider()}",
            "vcc-api-key": self.api_key,
        }
        data = None
        if method == "POST":
            headers["content-type"] = "application/json"
            data = json.dumps(body or {}).encode()
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            if e.code == 429 and not _retried:
                wait = min(int(e.headers.get("retry-after", "10") or 10), 60)
                time.sleep(wait)
                return self._request(method, url, body, _retried=True)
            raise VolvoAPIError(e.code, _error_message(text), url.split(".com", 1)[-1]) from None
        except urllib.error.URLError as e:
            raise VolvoAPIError(0, f"network error: {e.reason}", url) from None
        payload = json.loads(raw) if raw else {}
        # Most responses wrap the payload as {"status", "operationId", "data"}.
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload

    def _cv(self, method: str, path: str, body: dict | None = None):
        return self._request(method, CONNECTED_VEHICLE_BASE + path, body)

    # ------------------------------------------------------------ reads
    def vehicles(self) -> list[str]:
        return [v["vin"] for v in self._cv("GET", "/vehicles") or []]

    def status(self, vin: str, name: str):
        suffix, _scope = STATUS_ENDPOINTS[name]
        return self._cv("GET", f"/vehicles/{vin}{suffix}")

    def available_commands(self, vin: str) -> list[str]:
        return [c.get("command") for c in self._cv("GET", f"/vehicles/{vin}/commands") or []]

    def location(self, vin: str) -> dict:
        return self._request("GET", f"{LOCATION_BASE}/vehicles/{vin}/location")

    # ------------------------------------------------------------ commands
    def command(self, vin: str, name: str, runtime_minutes: int | None = None) -> dict:
        if name not in COMMANDS:
            raise ValueError(f"unknown command {name!r}; choose from {', '.join(COMMANDS)}")
        body = engine_start_body(runtime_minutes) if name == "engine-start" else None
        return self._cv("POST", f"/vehicles/{vin}/commands/{COMMANDS[name]}", body)


def engine_start_body(runtime_minutes: int | None) -> dict:
    minutes = 15 if runtime_minutes is None else int(runtime_minutes)
    if not 0 <= minutes <= 15:
        raise ValueError("engine runtime must be 0-15 minutes")
    return {"runtimeMinutes": minutes}


def _error_message(text: str) -> str:
    try:
        err = json.loads(text).get("error", {})
        return " - ".join(x for x in (err.get("message"), err.get("description")) if x) or text[:200]
    except (json.JSONDecodeError, AttributeError):
        return text[:200] or "no body"


def explain_error(err: VolvoAPIError, scope_hint: str = "") -> str:
    """Turn an API error into an actionable sentence."""
    if err.status == 401:
        return "token rejected or expired - run `volvo login` (or paste a fresh test token)"
    if err.status == 403:
        hint = f" (needs scope: {scope_hint})" if scope_hint else ""
        return f"forbidden{hint} - the scope wasn't granted, or the demo car is read-only"
    if err.status == 404:
        return "not available for this car"
    if err.status == 429:
        return "rate limited (100 req/min, 10 commands/min) - wait a minute"
    if err.status == 0:
        return err.message
    return f"HTTP {err.status}: {err.message}"
