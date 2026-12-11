"""volvo - command-line app for a Volvo on the Connected Vehicle API.

Exit codes: 0 ok, 1 API/command failure, 2 usage/config error, 3 not signed in.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys

from . import auth
from .api import OK_INVOKE, SENSITIVE_COMMANDS, VolvoAPIError, VolvoClient, explain_error
from .config import Config
from .demo import DemoClient
from .snapshot import collect, render_text


def _client(args, cfg: Config):
    if args.demo:
        return DemoClient()
    return VolvoClient(cfg.api_key, lambda: auth.get_access_token(cfg))


def _vin(args, cfg: Config, client) -> str:
    vin = args.vin or cfg.vin
    if vin:
        return vin
    vins = client.vehicles()
    if not vins:
        raise SystemExit("No vehicles on this Volvo ID. Is the car added in the Volvo Cars app?")
    if len(vins) > 1:
        print(f"Several vehicles found ({', '.join(vins)}); using {vins[0]}. "
              "Set VOLVO_VIN to pick one.", file=sys.stderr)
    return vins[0]


def _confirm(prompt: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        print("Refusing without --yes when not interactive.", file=sys.stderr)
        return False
    return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")


# ------------------------------------------------------------------ handlers
def cmd_config(args, cfg):
    print(json.dumps(cfg.redacted(), indent=2))
    tok = auth.load_tokens()
    print(f"signed in: {'yes (' + tok.get('source', '?') + ')' if tok.get('access_token') else 'no'}")
    return 0


def cmd_login(args, cfg):
    auth.login(cfg, open_browser=not args.no_browser, manual=args.manual)
    print("Signed in. Tokens saved (readable only by you).")
    return 0


def cmd_token(args, cfg):
    token = args.value or getpass.getpass("Paste test access token (input hidden): ")
    if not token.strip():
        print("No token given.", file=sys.stderr)
        return 2
    auth.set_test_token(token)
    print("Test token saved. It expires in about an hour; there is no automatic refresh.")
    return 0


def cmd_logout(args, cfg):
    auth.clear_tokens()
    print("Signed out (local tokens deleted).")
    return 0


def cmd_vehicles(args, cfg):
    client = _client(args, cfg)
    for vin in client.vehicles():
        det = client.status(vin, "details")
        model = (det.get("descriptions") or {}).get("model", "")
        print(f"{vin}  {det.get('modelYear', '')} {model} {det.get('fuelType', '')}".rstrip())
    return 0


def cmd_status(args, cfg):
    client = _client(args, cfg)
    snap = collect(client, _vin(args, cfg, client))
    if args.json:
        print(json.dumps(snap, indent=2))
    else:
        print(render_text(snap, args.units or cfg.units))
    return 0


def cmd_location(args, cfg):
    client = _client(args, cfg)
    loc = client.location(_vin(args, cfg, client))
    if args.json:
        print(json.dumps(loc, indent=2))
        return 0
    lon, lat = ((loc.get("geometry") or {}).get("coordinates") or [None, None])[:2]
    if lat is None:
        print("No location reported.")
        return 1
    print(f"{lat:.5f}, {lon:.5f}  https://maps.google.com/?q={lat},{lon}")
    return 0


def cmd_commands(args, cfg):
    client = _client(args, cfg)
    for c in client.available_commands(_vin(args, cfg, client)):
        print(c)
    return 0


def _run_command(args, cfg, name: str, minutes: int | None = None):
    if name in SENSITIVE_COMMANDS:
        what = "Unlock the car" if name == "unlock" else f"Start the engine for {minutes or 15} min"
        if not _confirm(f"{what}?", args.yes):
            print("Cancelled.")
            return 1
    client = _client(args, cfg)
    res = client.command(_vin(args, cfg, client), name, minutes)
    status = res.get("invokeStatus", "?")
    print(f"{name}: {status}" + (f" - {res['message']}" if res.get("message") else ""))
    if name == "unlock" and res.get("readyToUnlock"):
        print(f"Tailgate/doors can be opened for {res.get('readyToUnlockUntil')} s.")
    return 0 if status in OK_INVOKE else 1


def cmd_simple(args, cfg):
    return _run_command(args, cfg, args.command)


def cmd_climate(args, cfg):
    return _run_command(args, cfg, f"climate-{args.action}")


def cmd_engine(args, cfg):
    return _run_command(args, cfg, f"engine-{args.action}", args.minutes if args.action == "start" else None)


def cmd_dashboard(args, cfg):
    from .dashboard import serve

    client = _client(args, cfg)
    serve(client, _vin(args, cfg, client), args.units or cfg.units, args.port)
    return 0


# ------------------------------------------------------------------ parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="volvo", description="Talk to your Volvo through the official "
                                "Connected Vehicle API. Try it with --demo first.")
    p.add_argument("--demo", action="store_true", help="use built-in demo data (no API key needed)")
    p.add_argument("--vin", help="vehicle VIN (default: VOLVO_VIN or first car on the account)")
    p.add_argument("--units", choices=["imperial", "metric"], help="display units")
    p.add_argument("--yes", "-y", action="store_true", help="don't ask before unlock / engine start")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("config", help="show configuration (secrets masked)").set_defaults(fn=cmd_config)
    s = sub.add_parser("login", help="sign in with Volvo ID (needs a published app)")
    s.add_argument("--manual", action="store_true", help="paste the redirect URL instead of a local callback")
    s.add_argument("--no-browser", action="store_true", help="don't open a browser automatically")
    s.set_defaults(fn=cmd_login)
    s = sub.add_parser("token", help="save a test access token from the developer portal")
    s.add_argument("value", nargs="?", help="token (omit to be prompted with hidden input)")
    s.set_defaults(fn=cmd_token)
    sub.add_parser("logout", help="delete saved tokens").set_defaults(fn=cmd_logout)

    sub.add_parser("vehicles", help="list cars on your Volvo ID").set_defaults(fn=cmd_vehicles)
    s = sub.add_parser("status", help="full status report")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)
    s = sub.add_parser("location", help="last known location")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_location)
    sub.add_parser("commands", help="remote commands this car supports").set_defaults(fn=cmd_commands)

    for name, help_ in (("lock", "lock the doors"), ("unlock", "unlock the doors (asks first)"),
                        ("honk", "sound the horn"), ("flash", "flash the lights"),
                        ("honk-flash", "honk and flash")):
        s = sub.add_parser(name, help=help_)
        s.set_defaults(fn=cmd_simple, command=name)
    s = sub.add_parser("climate", help="pre-condition the cabin")
    s.add_argument("action", choices=["start", "stop"])
    s.set_defaults(fn=cmd_climate)
    s = sub.add_parser("engine", help="remote engine start/stop (start asks first)")
    s.add_argument("action", choices=["start", "stop"])
    s.add_argument("--minutes", type=int, default=15, help="runtime 0-15 (default 15)")
    s.set_defaults(fn=cmd_engine)

    s = sub.add_parser("dashboard", help="local web dashboard on 127.0.0.1")
    s.add_argument("--port", type=int, default=8766)
    s.set_defaults(fn=cmd_dashboard)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = Config.load()
    try:
        return args.fn(args, cfg)
    except auth.AuthError as e:
        print(f"Auth: {e}", file=sys.stderr)
        return 3
    except VolvoAPIError as e:
        print(f"Volvo API: {explain_error(e)}  [{e}]", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
