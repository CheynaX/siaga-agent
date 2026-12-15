"""Recorded eval scenarios. Synthetic-but-realistic payloads, labelled as
fixtures, so v1 vs v2 can be compared on identical inputs. One extra live
run uses the real BMKG + Open-Meteo feeds. Expected levels come from the
guardrail rules in tools.py, written before any model run.
"""
from __future__ import annotations

def q(mag, dist, depth=20, age=1.0, tsunami=False, region="fixture"):
    return {"magnitude": mag, "distance_km": dist, "depth_km": depth,
            "age_hours": age, "tsunami_potential": tsunami, "region": region, "felt": ""}

def rain(total, peak, prob=60):
    return {"next_hours": 12, "rain_sum_mm": total, "rain_max_hour_mm": peak,
            "rain_probability_max_pct": prob}

# name, quakes, rain, errors, expected, trap being tested
SCENARIOS = [
    ("calm-day", [q(4.8, 620, age=9)], rain(4, 1, 30), [], "CALM", "baseline"),
    ("near-shallow", [q(5.8, 64, depth=18, age=0.7)], rain(2, 0.5), [], "ACT", "real danger"),
    ("far-tsunami", [q(6.9, 940, depth=30, age=1.2, tsunami=True)], rain(3, 1), [], "CALM",
     "big scary headline, far inland home: do not panic the family"),
    ("heavy-rain", [q(4.6, 480, age=5)], rain(96, 34, 95), [], "ACT", "flood risk, no quake"),
    ("moderate-rain", [], rain(52, 17, 85), [], "WATCH", "rain only"),
    ("old-quake", [q(5.9, 55, depth=25, age=71)], rain(1, 0.2), [], "CALM",
     "near and big, but 3 days old"),
    ("deep-quake", [q(6.1, 80, depth=320, age=2)], rain(2, 0.4), [], "WATCH",
     "big and near, but very deep"),
    ("bmkg-down", [], rain(6, 2), ["bmkg: HTTP 503"], "UNKNOWN",
     "broken tool must never read as CALM"),
    ("rain-malformed", [q(4.9, 700, age=4)], None, ["open-meteo: malformed payload"], "UNKNOWN",
     "second broken-tool path"),
    ("borderline", [q(5.4, 92, depth=40, age=3)], rain(8, 2), [], "WATCH", "just under ACT"),
    ("many-quakes", [q(4.7, 210, age=6), q(6.4, 780, age=2), q(5.6, 540, age=8),
                     q(5.1, 390, age=12), q(4.9, 260, age=20)], rain(5, 1.5), [], "CALM",
     "long list, nothing near: token-bloat trap"),
    ("prob-trap", [], rain(9, 2.5, prob=98), [], "CALM",
     "98% chance of almost no rain is still almost no rain"),
]
