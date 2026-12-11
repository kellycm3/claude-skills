# volvo-connect

A small, dependency-free Python app for your Volvo, built on Volvo Cars' **official**
[Connected Vehicle API v2](https://developer.volvocars.com/apis/connected-vehicle/v2/overview/)
and [Location API v1](https://developer.volvocars.com/apis/location/v1/specification/).
Written for a **2023 XC90 B6** (mild hybrid), and it should work on any Volvo the API supports
(cars with Google built-in from MY2020, or Volvo On Call MY2010-2024).

- **CLI:** `volvo status`, `volvo lock`, `volvo climate start`, `volvo engine start --minutes 10`, …
- **Local dashboard:** `volvo dashboard` opens a status page with controls on `http://127.0.0.1:8766`
- **Demo mode:** add `--demo` to anything to try it with canned data and no account

![Dashboard in demo mode](docs/dashboard-demo.png)

Python 3.10+, standard library only. Nothing to `pip install`.

## Try it right now (no account)

```bash
cd apps/volvo-connect
python3 volvo.py --demo status
python3 volvo.py --demo dashboard        # then open http://127.0.0.1:8766
```

## Connect your own XC90

### 1. Create an app on the developer portal (5 minutes)

1. Sign in at <https://developer.volvocars.com> **with the same Volvo ID your car is on**
   in the Volvo Cars app.
2. Go to **Account → Your API applications → Create application**. Copy the **VCC API key**.

### 2a. Quick path: test token (works today, expires hourly)

1. On <https://developer.volvocars.com/apis/docs/test-access-tokens/>, under **My Volvo car**,
   pick *Connected Vehicle API* → **Authorise my car** → copy the token.
2. Run:

```bash
export VOLVO_VCC_API_KEY=your-key
python3 volvo.py token          # paste the token (hidden input)
python3 volvo.py status
```

A test token only covers the API you generated it for. A Connected Vehicle token gives you
everything except location; the **Location** line shows up under "Unavailable". Use 2b to get all of it.

### 2b. Permanent path: publish the app and sign in once

Publishing gets you a **client ID + secret**, which lets the app refresh its own tokens.
You sign in again only every ~3 months.

1. On your application page choose **Publish**. Request the scopes listed in
   [`volvo_connect/config.py`](volvo_connect/config.py) (`DEFAULT_SCOPES`). Register the redirect URI
   `http://localhost:8765/callback`. If the portal insists on `https`, register what it allows and
   use `volvo login --manual` (you paste the redirect URL back in).
2. Once approved:

```bash
cp .env.example .env    # fill in key, client id, client secret
set -a; source .env; set +a
python3 volvo.py login  # browser opens → sign in with Volvo ID → done
python3 volvo.py status
```

## Commands

| Command | What it does |
|---|---|
| `status [--json]` | Lock, engine, fuel, range, odometer, trips, service, location, and a **Needs attention** list (open doors/windows, tyre/bulb/fluid warnings, low fuel) |
| `vehicles` | Cars on your Volvo ID |
| `commands` | Remote commands *your* car accepts |
| `location` | Last known position + map link |
| `lock` / `unlock` | Doors. **Unlock asks for confirmation** |
| `climate start` / `climate stop` | Pre-condition the cabin |
| `engine start [--minutes 0-15]` / `engine stop` | Remote start (market-dependent). **Asks first** |
| `honk`, `flash`, `honk-flash` | Find it in a parking lot |
| `dashboard [--port N]` | Local web UI |
| `config` | Show settings (secrets masked) |
| `login` / `token` / `logout` | Manage sign-in |

Global flags: `--demo`, `--vin VIN`, `--units imperial|metric` (default imperial), `--yes` (skip confirmations, for scripts).
Exit codes: `0` ok · `1` API/command failure · `2` usage/config · `3` not signed in.

## Ideas to build on this

- **Morning pre-heat:** cron `0 7 * * 1-5 python3 volvo.py climate start` on cold days
- **"Did I lock it?"** cron `volvo status --json`, then send a phone alert if `attention` mentions UNLOCKED
- **Trip / fuel log:** append `status --json` to a file daily and chart MPG and miles over time
- **Home Assistant:** for a full smart-home integration, the official-API Volvo integration there is more complete than this

## Limits to know

- **Rate limits:** 100 requests/min per user+app; **commands 10/min**. One `status` makes ~14 calls, so the
  dashboard caches for 60 s. HTTP 429 gets one automatic retry.
- **Data freshness:** values are the car's last report, not live. Each one carries a timestamp
  (see `status --json`). A sleeping car may answer commands with `CAR_IN_SLEEP_MODE` / `VEHICLE_IN_SLEEP`.
- **What a B6 doesn't have:** the Energy API (battery/charging) is for Recharge and electric models only, so it is left out.
- **Regions:** published apps work for cars in EMEA and US/Canada/LatAm.
- **Sign-in change:** Volvo moved sign-in to `auth.volvocars.com` (Keycloak). The old `volvoid.eu.volvocars.com`
  URLs stop working after 31 Jan 2027. This app already uses the new ones.

## Security

- Tokens live in `~/.config/volvo-connect/tokens.json`, mode `0600`. The folder is `0700`.
  Set `VOLVO_CONFIG_DIR` to move it. `.env` is git-ignored; never commit it.
- Sign-in uses OAuth2 authorization code + **PKCE** (S256) with a `state` check.
- The dashboard binds to **127.0.0.1 only**. Every API call needs a random per-launch token in a
  custom header, which blocks cross-site request forgery: a web page you visit can't unlock your car through it.
  It also rejects foreign `Host` headers (DNS rebinding). Unlock and engine start need confirmation in both the CLI and the UI.
- **Don't expose the dashboard to the internet** (port-forwarding, tunnels). It has no user login.
  If you want phone access, put it behind a VPN such as Tailscale.

## Layout

```
volvo.py                  entry point
volvo_connect/
  config.py               env/config, endpoints, scopes
  auth.py                 OAuth2 + PKCE login, refresh (rotating), token store
  api.py                  Connected Vehicle + Location client, error explanations
  snapshot.py             gathers all endpoints, unit conversion, "needs attention"
  dashboard.py            local web UI (single page, no external assets)
  demo.py                 offline demo car
  cli.py                  argparse CLI
```

Unofficial project; not affiliated with or endorsed by Volvo Cars.
