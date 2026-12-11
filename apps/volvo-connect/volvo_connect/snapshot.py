"""Collect every status endpoint into one snapshot and decide what needs attention.

One failing endpoint (scope not granted, not supported on this car) never sinks the
whole snapshot: it is recorded under ``errors`` and the rest still renders.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .api import STATUS_ENDPOINTS, VolvoAPIError, explain_error

KM_TO_MI = 0.621371
L_TO_GAL = 0.264172
FUEL_TANK_L = 71  # 2023 XC90 B6 tank, used only for the "low fuel" heuristic
OK_VALUES = {"NO_WARNING", "CLOSED", "LOCKED", "UNSPECIFIED", "STOPPED", "AVAILABLE", ""}


def collect(client, vin: str) -> dict:
    snap = {"vin": vin, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "data": {}, "errors": {}}
    for name, (_path, scope) in STATUS_ENDPOINTS.items():
        try:
            snap["data"][name] = client.status(vin, name)
        except VolvoAPIError as e:
            snap["errors"][name] = explain_error(e, scope)
    try:
        snap["data"]["location"] = client.location(vin)
    except VolvoAPIError as e:
        snap["errors"]["location"] = explain_error(e, "location:read")
    snap["attention"] = attention(snap["data"])
    return snap


# ------------------------------------------------------------------ units
def convert(value, unit: str | None, units: str) -> tuple[str, str]:
    """Return (value, unit) as display strings, converting to imperial if asked."""
    if value is None:
        return "-", ""
    unit = (unit or "").strip()
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value), unit
    u = unit.lower()
    if units == "imperial":
        if u == "km":
            return f"{num * KM_TO_MI:,.0f}", "mi"
        if u == "km/h":
            return f"{num * KM_TO_MI:,.0f}", "mph"
        if u in ("l", "liters", "litres"):
            return f"{num * L_TO_GAL:,.1f}", "gal"
        if u == "l/100km" and num > 0:
            return f"{235.215 / num:,.1f}", "mpg"
    return (f"{num:,.0f}" if num.is_integer() else f"{num:,.1f}"), unit


def _val(section: dict | None, key: str):
    item = (section or {}).get(key) or {}
    return item.get("value"), item.get("unit")


def _label(key: str) -> str:
    out = "".join(" " + c.lower() if c.isupper() else c for c in key)
    return out.replace(" warning", "").strip().capitalize()


# ------------------------------------------------------------------ attention
def attention(data: dict) -> list[str]:
    items: list[str] = []
    lock, _ = _val(data.get("doors"), "centralLock")
    if lock == "UNLOCKED":
        items.append("Car is UNLOCKED")
    for section in ("doors", "windows"):
        for key, item in (data.get(section) or {}).items():
            if key == "centralLock":
                continue
            v = (item or {}).get("value")
            if v in ("OPEN", "AJAR"):
                items.append(f"{_label(key)} is {v.lower()}")
    for key, item in (data.get("tyres") or {}).items():
        v = (item or {}).get("value")
        if v and v not in OK_VALUES:
            items.append(f"Tyre {_label(key).lower()}: {v.replace('_', ' ').lower()}")
    for section in ("warnings", "engine", "brakes"):
        for key, item in (data.get(section) or {}).items():
            v = (item or {}).get("value")
            if v and v not in OK_VALUES:
                items.append(f"{_label(key)}: {v.replace('_', ' ').lower()}")
    diag = data.get("diagnostics") or {}
    for key in ("serviceWarning", "washerFluidLevelWarning"):
        v, _ = _val(diag, key)
        if v and v not in OK_VALUES:
            items.append(f"{_label(key)}: {v.replace('_', ' ').lower()}")
    fuel, _ = _val(data.get("fuel"), "fuelAmount")
    try:
        if fuel is not None and float(fuel) < FUEL_TANK_L * 0.15:
            items.append("Fuel is low")
    except (TypeError, ValueError):
        pass
    return items


# ------------------------------------------------------------------ text render
def render_text(snap: dict, units: str = "imperial") -> str:
    d = snap["data"]
    det = d.get("details") or {}
    desc = det.get("descriptions") or {}
    lines = [f"{det.get('modelYear', '')} Volvo {desc.get('model', 'vehicle')}  "
             f"VIN {snap['vin']}  ({det.get('fuelType', '').lower() or 'fuel type ?'})",
             f"Fetched {snap['fetched_at']}", ""]

    lock, _ = _val(d.get("doors"), "centralLock")
    eng, _ = _val(d.get("engine_status"), "engineStatus")
    lines.append(f"  Lock      {lock or '-'}")
    lines.append(f"  Engine    {eng or '-'}")

    fuel = _val(d.get("fuel"), "fuelAmount")
    odo = _val(d.get("odometer"), "odometer")
    stats = d.get("statistics") or {}
    for label, (v, u) in (("Fuel", fuel), ("Odometer", odo),
                          ("Range", _val(stats, "distanceToEmpty")),
                          ("Avg use", _val(stats, "averageFuelConsumption")),
                          ("Trip A", _val(stats, "tripMeter1")),
                          ("Trip B", _val(stats, "tripMeter2"))):
        val, unit = convert(v, u, units)
        lines.append(f"  {label:<9} {val} {unit}".rstrip())

    diag = d.get("diagnostics") or {}
    dist = convert(*_val(diag, "distanceToService"), units)
    time_left = _val(diag, "timeToService")
    if dist[0] != "-" or time_left[0] is not None:
        lines.append(f"  Service   in {dist[0]} {dist[1]} or {time_left[0]} {time_left[1] or ''}".rstrip())

    loc = d.get("location") or {}
    coords = (loc.get("geometry") or {}).get("coordinates") or []
    if len(coords) >= 2:
        lines.append(f"  Location  {coords[1]:.5f}, {coords[0]:.5f}  "
                     f"https://maps.google.com/?q={coords[1]},{coords[0]}")

    lines.append("")
    if snap["attention"]:
        lines.append("Needs attention:")
        lines += [f"  ! {a}" for a in snap["attention"]]
    else:
        lines.append("All clear: locked, closed, no warnings.")
    if snap["errors"]:
        lines.append("")
        lines.append("Unavailable:")
        lines += [f"  - {k}: {v}" for k, v in snap["errors"].items()]
    return "\n".join(lines)
