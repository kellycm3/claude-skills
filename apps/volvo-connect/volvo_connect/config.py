"""Configuration: environment variables, with an optional JSON config file.

Precedence: environment variable > config file > default.
Nothing here is ever printed in full; see ``Config.redacted()``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("VOLVO_CONFIG_DIR", Path.home() / ".config" / "volvo-connect"))
CONFIG_FILE = CONFIG_DIR / "config.json"
TOKEN_FILE = CONFIG_DIR / "tokens.json"

AUTH_URL = "https://auth.volvocars.com/realms/volvocars/protocol/openid-connect/auth"
TOKEN_URL = "https://auth.volvocars.com/realms/volvocars/protocol/openid-connect/token"
CONNECTED_VEHICLE_BASE = "https://api.volvocars.com/connected-vehicle/v2"
LOCATION_BASE = "https://api.volvocars.com/location/v1"

# Scopes for a non-electric (B5/B6 mild hybrid) car. Energy API scopes are left
# out on purpose: they only return data for Recharge / pure-electric models.
DEFAULT_SCOPES = [
    "openid",
    "conve:vehicle_relation",
    "conve:doors_status",
    "conve:lock_status",
    "conve:windows_status",
    "conve:engine_status",
    "conve:odometer_status",
    "conve:command_accessibility",
    "conve:fuel_status",
    "conve:trip_statistics",
    "conve:diagnostics_workshop",
    "conve:diagnostics_engine_status",
    "conve:brake_status",
    "conve:tyre_status",
    "conve:warnings",
    "conve:commands",
    "conve:climatization_start_stop",
    "conve:lock",
    "conve:unlock",
    "conve:engine_start_stop",
    "conve:honk_flash",
    "location:read",
]


def _file_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


@dataclass
class Config:
    api_key: str = ""
    client_id: str = ""
    client_secret: str = ""
    redirect_uri: str = "http://localhost:8765/callback"
    vin: str = ""
    units: str = "imperial"  # imperial | metric
    scopes: list[str] = field(default_factory=lambda: list(DEFAULT_SCOPES))

    @classmethod
    def load(cls) -> "Config":
        f = _file_config()

        def pick(env: str, key: str, default: str = "") -> str:
            return os.environ.get(env) or f.get(key) or default

        scopes = os.environ.get("VOLVO_SCOPES")
        return cls(
            api_key=pick("VOLVO_VCC_API_KEY", "api_key"),
            client_id=pick("VOLVO_CLIENT_ID", "client_id"),
            client_secret=pick("VOLVO_CLIENT_SECRET", "client_secret"),
            redirect_uri=pick("VOLVO_REDIRECT_URI", "redirect_uri", cls.redirect_uri),
            vin=pick("VOLVO_VIN", "vin"),
            units=pick("VOLVO_UNITS", "units", "imperial"),
            scopes=scopes.split() if scopes else f.get("scopes") or list(DEFAULT_SCOPES),
        )

    def redacted(self) -> dict:
        def mask(v: str) -> str:
            return "(not set)" if not v else f"{v[:4]}…({len(v)} chars)"

        return {
            "api_key": mask(self.api_key),
            "client_id": mask(self.client_id),
            "client_secret": mask(self.client_secret),
            "redirect_uri": self.redirect_uri,
            "vin": self.vin or "(auto: first vehicle on account)",
            "units": self.units,
            "config_file": str(CONFIG_FILE),
            "token_file": str(TOKEN_FILE),
        }


def ensure_private_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)


def write_private(path: Path, data: dict) -> None:
    """Write JSON readable only by the current user."""
    ensure_private_dir()
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)
