#!/usr/bin/env python3
"""Run the 12 recorded scenarios in v1 and v2, traced to Sentry.

Usage:
  SENTRY_DSN=... LLM_BASE_URL=... LLM_MODEL=... python3 eval.py
  python3 eval.py --live        # one extra run on real BMKG/Open-Meteo data
Writes runs/results.json and prints the comparison table used in the post.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from siaga import agent, scenarios, tools, tracing  # noqa: E402


def summarise(rows: list[dict], mode: str) -> dict:
    mine = [r for r in rows if r["mode"] == mode]
    return {
        "mode": mode,
        "runs": len(mine),
        "correct": sum(r["correct"] for r in mine),
        "dangerous_calm": sum(r["dangerous_calm"] for r in mine),
        "false_alarm": sum(r["false_alarm"] for r in mine),
        "median_input_tokens": int(statistics.median(r["input_tokens"] for r in mine)),
        "total_input_tokens": sum(r["input_tokens"] for r in mine),
        "total_output_tokens": sum(r["output_tokens"] for r in mine),
        "median_model_calls": statistics.median(r["model_calls"] for r in mine),
        "duplicate_tool_calls": sum(r["duplicate_tool_calls"] for r in mine),
        "tool_result_chars": sum(r["tool_result_chars"] for r in mine),
        "guardrail_corrections": sum(r["guardrail_corrected"] for r in mine),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="also run once on live data")
    ap.add_argument("--modes", default="v1,v2")
    args = ap.parse_args()
    sentry_on = tracing.init_sentry()
    print(f"Sentry tracing: {'ON' if sentry_on else 'OFF (no SENTRY_DSN, local spans only)'}")
    rows = []
    for name, quakes, rain, errors, expected, trap in scenarios.SCENARIOS:
        for mode in args.modes.split(","):
            sit = tools.Situation(quakes=list(quakes), rain=rain, errors=list(errors))
            row = agent.run(sit, mode, scenario=name)
            row["expected"] = expected
            row["trap"] = trap
            row["correct"] = row["verdict"]["level"] == expected
            row["dangerous_calm"] = row["verdict"]["level"] == "CALM" and expected != "CALM"
            row["false_alarm"] = row["verdict"]["level"] in ("WATCH", "ACT") and expected == "CALM"
            rows.append(row)
            print(f"{mode} {name:16s} expected={expected:8s} got={row['verdict']['level']:8s} "
                  f"in={row['input_tokens']:6d} out={row['output_tokens']:5d} "
                  f"model_calls={row['model_calls']} dup_tools={row['duplicate_tool_calls']}")
    if args.live:
        sit = tools.Situation()
        try:
            sit.quakes = tools.fetch_quakes()
        except Exception as exc:  # noqa: BLE001
            sit.errors.append(f"bmkg: {exc}")
        try:
            sit.rain = tools.fetch_rain()
        except Exception as exc:  # noqa: BLE001
            sit.errors.append(f"open-meteo: {exc}")
        for mode in args.modes.split(","):
            row = agent.run(sit, mode, scenario="live-kediri")
            row["expected"] = row["guardrail_level"]
            row["correct"] = row["verdict"]["level"] == row["expected"]
            row["dangerous_calm"] = row["false_alarm"] = False
            rows.append(row)
            print(f"{mode} live-kediri     verdict={row['verdict']['level']} "
                  f"headline={row['verdict']['headline'][:90]}")
    tracing.flush()
    out = pathlib.Path(__file__).parent / "runs" / "results.json"
    out.parent.mkdir(exist_ok=True)
    summaries = [summarise([r for r in rows if r["scenario"] != "live-kediri"], m)
                 for m in args.modes.split(",")]
    out.write_text(json.dumps({"summary": summaries, "rows": rows}, indent=2))
    print("\n" + json.dumps(summaries, indent=2))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
