import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from siaga import scenarios, tools  # noqa: E402


def test_haversine_kediri_surabaya():
    # Kediri -> Surabaya is roughly 90 km
    d = tools.haversine_km(-7.8166, 112.0118, -7.2575, 112.7521)
    assert 80 < d < 105


def test_guardrail_matches_every_scenario_label():
    for name, quakes, rain, errors, expected, _trap in scenarios.SCENARIOS:
        sit = tools.Situation(quakes=quakes, rain=rain, errors=errors)
        level, _ = tools.guardrail_level(sit)
        assert level == expected, f"{name}: guardrail {level} != label {expected}"


def test_missing_data_is_never_calm():
    sit = tools.Situation(quakes=[], rain={"rain_sum_mm": 0, "rain_max_hour_mm": 0},
                          errors=["bmkg: HTTP 503"])
    assert tools.guardrail_level(sit)[0] == "UNKNOWN"


def test_parse_bmkg_compacts_and_sorts_by_distance():
    payload = {"Infogempa": {"gempa": [
        {"Coordinates": "-8.5,115.2", "Magnitude": "5.6", "Kedalaman": "40 km",
         "Wilayah": "Bali", "Potensi": "Tidak berpotensi tsunami",
         "DateTime": "2026-12-15T00:00:00+00:00", "Dirasakan": ""},
        {"Coordinates": "-7.9,112.2", "Magnitude": "5.1", "Kedalaman": "15 km",
         "Wilayah": "Jawa Timur", "Potensi": "Tidak berpotensi tsunami",
         "DateTime": "2026-12-15T01:00:00+00:00", "Dirasakan": "III Kediri"},
    ]}}
    from datetime import datetime, timezone
    quakes = tools.parse_bmkg(payload, now=datetime(2026, 12, 15, 2, tzinfo=timezone.utc))
    assert quakes[0]["region"] == "Jawa Timur"
    assert quakes[0]["distance_km"] < 40
    assert quakes[0]["tsunami_potential"] is False
    assert quakes[1]["age_hours"] == 2.0


def test_summarise_rain():
    hourly = {"precipitation": [10.0] * 12 + [99.0] * 12,
              "precipitation_probability": [90] * 24}
    s = tools.summarise_rain(hourly)
    assert s == {"next_hours": 12, "rain_sum_mm": 120.0,
                 "rain_max_hour_mm": 10.0, "rain_probability_max_pct": 90.0}
