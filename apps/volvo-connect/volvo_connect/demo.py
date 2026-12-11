"""Offline demo client: same interface as VolvoClient, canned XC90 B6 data.

Lets you try the CLI and dashboard with no API key, and is what the self-test uses.
The VIN is obviously fake.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .api import COMMANDS, VolvoAPIError, engine_start_body

DEMO_VIN = "YV4DEMO00XC90B6P1"


def _ts() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _v(value, unit=None):
    d = {"value": value, "timestamp": _ts()}
    if unit:
        d["unit"] = unit
    return d


class DemoClient:
    def __init__(self):
        self.locked = True
        self.climate = False
        self.engine = False

    def vehicles(self):
        return [DEMO_VIN]

    def status(self, vin, name):
        self._check(vin)
        data = {
            "details": {"vin": vin, "modelYear": 2023, "gearbox": "AUTOMATIC",
                        "fuelType": "PETROL", "externalColour": "Crystal White",
                        "descriptions": {"model": "XC90", "upholstery": "Leather", "steering": "LEFT"},
                        "images": {}},
            "doors": {"centralLock": _v("LOCKED" if self.locked else "UNLOCKED"),
                      "frontLeftDoor": _v("CLOSED"), "frontRightDoor": _v("CLOSED"),
                      "rearLeftDoor": _v("CLOSED"), "rearRightDoor": _v("CLOSED"),
                      "hood": _v("CLOSED"), "tailgate": _v("CLOSED"), "tankLid": _v("CLOSED")},
            "windows": {"frontLeftWindow": _v("CLOSED"), "frontRightWindow": _v("CLOSED"),
                        "rearLeftWindow": _v("CLOSED"), "rearRightWindow": _v("AJAR"),
                        "sunroof": _v("CLOSED")},
            "engine_status": {"engineStatus": _v("RUNNING" if self.engine else "STOPPED")},
            "engine": {"oilLevelWarning": _v("NO_WARNING"), "engineCoolantLevelWarning": _v("NO_WARNING")},
            "fuel": {"fuelAmount": _v(48.5, "l")},
            "odometer": {"odometer": _v(28412, "km")},
            "statistics": {"averageSpeed": _v("42", "km/h"), "distanceToEmpty": _v("520", "km"),
                           "tripMeter1": _v("1234.5", "km"), "tripMeter2": _v("88.2", "km"),
                           "averageFuelConsumption": _v("9.1", "l/100km")},
            "tyres": {"frontLeft": _v("NO_WARNING"), "frontRight": _v("NO_WARNING"),
                      "rearLeft": _v("LOW_PRESSURE"), "rearRight": _v("NO_WARNING")},
            "warnings": {"brakeLightLeftWarning": _v("NO_WARNING"),
                         "brakeLightRightWarning": _v("NO_WARNING"),
                         "fogLightFrontWarning": _v("NO_WARNING"),
                         "turnIndicationRearLeftWarning": _v("NO_WARNING")},
            "diagnostics": {"serviceWarning": _v("NO_WARNING"), "serviceTrigger": _v("DISTANCE"),
                            "distanceToService": _v(6100, "km"), "timeToService": _v(4, "months"),
                            "engineHoursToService": _v(310, "h"),
                            "washerFluidLevelWarning": _v("TOO_LOW")},
            "brakes": {"brakeFluidLevelWarning": _v("NO_WARNING")},
            "command_accessibility": {"availabilityStatus": _v("AVAILABLE")},
        }
        return data[name]

    def available_commands(self, vin):
        self._check(vin)
        return ["LOCK", "LOCK_REDUCED_GUARD", "UNLOCK", "CLIMATIZATION_START", "CLIMATIZATION_STOP",
                "ENGINE_START", "ENGINE_STOP", "HONK", "FLASH", "HONK_AND_FLASH"]

    def location(self, vin):
        self._check(vin)
        return {"type": "Feature", "properties": {"timestamp": _ts(), "heading": "90"},
                "geometry": {"type": "Point", "coordinates": [-87.6298, 41.8781, 0]}}

    def command(self, vin, name, runtime_minutes=None):
        self._check(vin)
        if name not in COMMANDS:
            raise ValueError(f"unknown command {name!r}")
        if name in ("lock", "lock-reduced-guard"):
            self.locked = True
        elif name == "unlock":
            self.locked = False
        elif name == "climate-start":
            self.climate = True
        elif name == "climate-stop":
            self.climate = False
        elif name == "engine-start":
            engine_start_body(runtime_minutes)
            self.engine = True
        elif name == "engine-stop":
            self.engine = False
        return {"vin": vin, "invokeStatus": "COMPLETED", "message": "demo"}

    @staticmethod
    def _check(vin):
        if vin != DEMO_VIN:
            raise VolvoAPIError(404, "vehicle not found", f"/vehicles/{vin}")
