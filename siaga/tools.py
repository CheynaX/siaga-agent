"""Siaga tools: BMKG earthquakes + Open-Meteo rain, compacted for an LLM.

Data sources (free, no key):
- BMKG open data: https://data.bmkg.go.id/DataMKG/TEWS/gempaterkini.json
  (15 latest M5.0+) and gempadirasakan.json (15 latest felt).
  Attribution: BMKG (Badan Meteorologi, Klimatologi, dan Geofisika).
- Open-Meteo forecast: https://api.open-meteo.com/v1/forecast (CC BY 4.0).

Siaga is a family heads-up tool, NOT an official early-warning system.
Always follow BMKG guidance for real emergencies.
"""
from __future__ import annotations

import json
import math
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone

BMKG_M5 = "https://data.bmkg.go.id/DataMKG/TEWS/gempaterkini.json"
BMKG_FELT = "https://data.bmkg.go.id/DataMKG/TEWS/gempadirasakan.json"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"

# Kediri, East Java (default home base)
HOME = {"name": "Kediri", "lat": -7.8166, "lon": 112.0118}

LEVELS = ("CALM", "WATCH", "ACT", "UNKNOWN")


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 1)


def _get_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": "siaga-agent/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_bmkg(payload: dict, home=HOME, now=None) -> list[dict]:
    """Normalise a BMKG feed into compact quake dicts with distance + age."""
    now = now or datetime.now(timezone.utc)
    rows = payload.get("Infogempa", {}).get("gempa", [])
    if isinstance(rows, dict):
        rows = [rows]
    out = []
    for row in rows:
        try:
            lat_s, lon_s = str(row["Coordinates"]).split(",")
            lat, lon = float(lat_s), float(lon_s)
            mag = float(row["Magnitude"])
            depth = float(str(row["Kedalaman"]).replace(" km", "").strip())
            when = datetime.fromisoformat(str(row["DateTime"]).replace("Z", "+00:00"))
        except (KeyError, ValueError, AttributeError):
            continue
        out.append({
            "magnitude": mag,
            "depth_km": depth,
            "distance_km": haversine_km(home["lat"], home["lon"], lat, lon),
            "region": row.get("Wilayah", ""),
            "tsunami_potential": "berpotensi" in str(row.get("Potensi", "")).lower()
                and "tidak" not in str(row.get("Potensi", "")).lower(),
            "age_hours": round((now - when).total_seconds() / 3600, 2),
            "felt": row.get("Dirasakan", ""),
        })
    return sorted(out, key=lambda q: q["distance_km"])


def fetch_quakes(home=HOME) -> list[dict]:
    quakes: list[dict] = []
    seen = set()
    for url in (BMKG_M5, BMKG_FELT):
        for q in parse_bmkg(_get_json(url), home):
            key = (q["magnitude"], q["region"], q["age_hours"])
            if key not in seen:
                seen.add(key)
                quakes.append(q)
    return sorted(quakes, key=lambda q: q["distance_km"])


def summarise_rain(hourly: dict, hours: int = 12) -> dict:
    precip = [float(x or 0) for x in hourly.get("precipitation", [])[:hours]]
    prob = [float(x or 0) for x in hourly.get("precipitation_probability", [])[:hours]]
    if not precip:
        raise ValueError("rain payload has no hourly precipitation")
    return {
        "next_hours": hours,
        "rain_sum_mm": round(sum(precip), 1),
        "rain_max_hour_mm": round(max(precip), 1),
        "rain_probability_max_pct": round(max(prob), 0) if prob else None,
    }


def fetch_rain(home=HOME) -> dict:
    url = (
        f"{OPEN_METEO}?latitude={home['lat']}&longitude={home['lon']}"
        "&hourly=precipitation,precipitation_probability"
        "&forecast_days=2&timezone=Asia%2FJakarta"
    )
    return summarise_rain(_get_json(url).get("hourly", {}))


@dataclass
class Situation:
    quakes: list[dict] = field(default_factory=list)
    rain: dict | None = None
    errors: list[str] = field(default_factory=list)


def guardrail_level(sit: Situation) -> tuple[str, list[str]]:
    """Deterministic safety rules. The model explains; code decides.

    Missing data is never CALM: if a source failed, the level is UNKNOWN.
    """
    reasons: list[str] = []
    if sit.errors:
        return "UNKNOWN", [f"data source failed: {e}" for e in sit.errors]
    level = "CALM"
    for q in sit.quakes:
        mag, dist, depth, age = q["magnitude"], q["distance_km"], q["depth_km"], q["age_hours"]
        if q.get("tsunami_potential") and mag >= 6.0 and dist <= 300 and age <= 6:
            level = "ACT"; reasons.append(f"tsunami-potential M{mag} at {dist} km")
        elif mag >= 5.5 and dist <= 100 and depth <= 70 and age <= 6:
            level = "ACT"; reasons.append(f"shallow M{mag} only {dist} km away, {age}h ago")
        elif level != "ACT" and age <= 24 and (
            (mag >= 5.0 and dist <= 300) or (mag >= 4.5 and dist <= 100)
        ):
            level = "WATCH"; reasons.append(f"M{mag} at {dist} km, {age}h ago")
    if sit.rain:
        s, m = sit.rain["rain_sum_mm"], sit.rain["rain_max_hour_mm"]
        if s >= 80 or m >= 30:
            level = "ACT"; reasons.append(f"heavy rain: {s} mm/12h, peak {m} mm/h")
        elif level != "ACT" and (s >= 40 or m >= 15):
            level = "WATCH"; reasons.append(f"rain: {s} mm/12h, peak {m} mm/h")
    if not reasons:
        reasons.append("no nearby recent quake and no heavy rain in the next 12h")
    return level, reasons
