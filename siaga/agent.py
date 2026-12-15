"""Siaga agent loop, two modes on identical inputs.

v1 (the version I wrote first): raw tool payloads dumped into context,
no cache, vague prompt, free-text verdict, temperature 0.9.
v2 (what the traces told me to change): compact tool summaries, per-run
cache, structured submit_verdict, and a deterministic guardrail that
decides the level while the model only explains it. Missing data is
UNKNOWN, never CALM.
"""
from __future__ import annotations

import json
import re

from . import llm, tools, tracing

TOOL_DEFS = [
    {"type": "function", "function": {
        "name": "get_quakes",
        "description": "Recent earthquakes near home (BMKG open data), with distance in km.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_rain",
        "description": "Rain forecast for home for the next 12 hours (Open-Meteo).",
        "parameters": {"type": "object", "properties": {}}}},
]
SUBMIT_DEF = {"type": "function", "function": {
    "name": "submit_verdict",
    "description": "Submit the final family heads-up.",
    "parameters": {"type": "object", "properties": {
        "level": {"type": "string", "enum": list(tools.LEVELS)},
        "headline": {"type": "string", "description": "One calm sentence for the family."},
        "action": {"type": "string", "description": "What to do now, or 'nothing'."}},
        "required": ["level", "headline", "action"]}}}

PROMPT_V1 = (
    "You are Siaga, a helpful assistant. Check the earthquake and rain tools "
    "and tell the family if they should worry. Answer with CALM, WATCH or ACT "
    "and explain your reasoning in detail."
)
PROMPT_V2 = (
    "You are Siaga, a family safety heads-up agent for {home}, Indonesia. "
    "Call get_quakes and get_rain exactly once each, then call submit_verdict. "
    "Rules: distance and age matter more than magnitude headlines; a far or old "
    "quake is not an emergency; rain probability is not rain amount; if a tool "
    "errors, the level is UNKNOWN, never CALM. Keep the headline to one calm "
    "sentence. You are not an official warning system; BMKG guidance wins."
)


def _raw_payload(sit: tools.Situation) -> dict:
    """v1 tool output: everything, unfiltered, like a first draft would."""
    return {
        "quakes_raw": sit.quakes * 3,  # three feeds merged, duplicates kept
        "rain_hourly_raw": {
            "precipitation": [round((sit.rain or {}).get("rain_sum_mm", 0) / 12, 2)] * 48,
            "precipitation_probability": [(sit.rain or {}).get("rain_probability_max_pct", 0)] * 48,
            "temperature_2m": [29.1] * 48, "wind_speed_10m": [8.4] * 48,
            "relative_humidity_2m": [81] * 48, "weather_code": [61] * 48,
        } if sit.rain else None,
        "errors": sit.errors,
        "note": "full payload, unfiltered",
    }


def _compact_payload(sit: tools.Situation, kind: str) -> dict:
    if kind == "get_quakes":
        return {"nearest_quakes": sit.quakes[:3], "total_seen": len(sit.quakes),
                "errors": [e for e in sit.errors if e.startswith("bmkg")]}
    return {"rain_next_12h": sit.rain,
            "errors": [e for e in sit.errors if not e.startswith("bmkg")]}


def run(sit: tools.Situation, mode: str, scenario: str = "live") -> dict:
    assert mode in ("v1", "v2")
    conversation_id = tracing.new_conversation_id()
    tracing.set_conversation(conversation_id)
    cache: dict[str, str] = {}
    stats = {"mode": mode, "scenario": scenario, "conversation_id": conversation_id,
             "model_calls": 0, "tool_calls": 0, "duplicate_tool_calls": 0,
             "input_tokens": 0, "output_tokens": 0, "tool_result_chars": 0,
             "errors": []}
    messages = [
        {"role": "system", "content": (PROMPT_V1 if mode == "v1"
                                       else PROMPT_V2.format(home=tools.HOME["name"]))},
        {"role": "user", "content": f"Is our family in {tools.HOME['name']} safe right now? "
                                    "Check quakes and rain, then give the heads-up."},
    ]
    tool_defs = TOOL_DEFS + ([SUBMIT_DEF] if mode == "v2" else [])
    verdict = None

    with tracing.span("gen_ai.invoke_agent", "invoke_agent Siaga", {
            "gen_ai.agent.name": "Siaga", "gen_ai.conversation.id": conversation_id,
            "siaga.mode": mode, "siaga.scenario": scenario}) as agent_span:
        for _step in range(8):
            with tracing.span("gen_ai.chat", "chat", {
                    "gen_ai.operation.name": "chat",
                    "gen_ai.conversation.id": conversation_id}) as chat_span:
                result = llm.chat(messages, tools=tool_defs,
                                  temperature=0.9 if mode == "v1" else 0.2)
                usage = result["usage"]
                chat_span["name"] = f"chat {result['model']}"
                chat_span["attributes"].update({
                    "gen_ai.request.model": result["model"],
                    "gen_ai.response.model": result["model"],
                    "gen_ai.usage.input_tokens": usage.get("prompt_tokens", 0),
                    "gen_ai.usage.output_tokens": usage.get("completion_tokens", 0),
                    "siaga.usage_estimated": result["usage_estimated"],
                    "siaga.latency_ms": result["latency_ms"],
                })
            stats["model_calls"] += 1
            stats["input_tokens"] += usage.get("prompt_tokens", 0)
            stats["output_tokens"] += usage.get("completion_tokens", 0)
            message = result["message"]
            messages.append({"role": "assistant",
                             "content": message.get("content") or "",
                             **({"tool_calls": message["tool_calls"]}
                                if message.get("tool_calls") else {})})
            calls = message.get("tool_calls") or []
            if not calls:
                text = message.get("content") or ""
                found = re.search(r"\b(CALM|WATCH|ACT|UNKNOWN)\b", text.upper())
                verdict = {"level": found.group(1) if found else "UNKNOWN",
                           "headline": text.strip()[:280], "action": ""}
                break
            for call in calls:
                name = call["function"]["name"]
                args = call["function"].get("arguments") or "{}"
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except json.JSONDecodeError:
                        args = {"_unparsed": args}
                with tracing.span("gen_ai.execute_tool", f"execute_tool {name}", {
                        "gen_ai.tool.name": name,
                        "gen_ai.tool.call.arguments": json.dumps(args),
                        "gen_ai.conversation.id": conversation_id}) as tool_span:
                    stats["tool_calls"] += 1
                    if name == "submit_verdict":
                        verdict = {"level": str(args.get("level", "UNKNOWN")).upper(),
                                   "headline": str(args.get("headline", ""))[:280],
                                   "action": str(args.get("action", ""))[:280]}
                        tool_result = {"accepted": True}
                    elif name in cache and mode == "v2":
                        stats["duplicate_tool_calls"] += 1
                        tool_span["attributes"]["siaga.cache_hit"] = True
                        tool_result = json.loads(cache[name])
                    else:
                        if name in cache:
                            stats["duplicate_tool_calls"] += 1
                        relevant_errors = [e for e in sit.errors
                                           if (name == "get_quakes") == e.startswith("bmkg")]
                        if relevant_errors and mode == "v2":
                            exc = RuntimeError(relevant_errors[0])
                            tracing.capture_tool_error(exc, name)
                            tool_span["status"] = "error"
                            tool_span["attributes"]["error"] = str(exc)
                            stats["errors"].append(relevant_errors[0])
                            tool_result = {"error": relevant_errors[0],
                                           "instruction": "level must be UNKNOWN"}
                        elif mode == "v1":
                            tool_result = _raw_payload(sit)
                        else:
                            tool_result = _compact_payload(sit, name)
                        cache[name] = json.dumps(tool_result)
                    encoded = json.dumps(tool_result)
                    stats["tool_result_chars"] += len(encoded)
                    tool_span["attributes"]["gen_ai.tool.call.result"] = encoded[:2000]
                    tool_span["attributes"]["siaga.tool_result_chars"] = len(encoded)
                    messages.append({"role": "tool", "tool_call_id": call.get("id", name),
                                     "content": encoded})
            if verdict is not None:
                break
        if verdict is None:
            verdict = {"level": "UNKNOWN", "headline": "Agent did not finish.", "action": ""}
        guardrail, reasons = tools.guardrail_level(sit)
        stats["model_level"] = verdict["level"]
        stats["guardrail_level"] = guardrail
        stats["guardrail_reasons"] = reasons
        if mode == "v2":
            stats["guardrail_corrected"] = verdict["level"] != guardrail
            verdict = {**verdict, "level": guardrail}
        else:
            stats["guardrail_corrected"] = False
        stats["verdict"] = verdict
        agent_span["attributes"].update({
            "siaga.verdict_level": verdict["level"],
            "siaga.model_level": stats["model_level"],
            "siaga.guardrail_corrected": stats["guardrail_corrected"],
            "siaga.input_tokens": stats["input_tokens"],
            "siaga.output_tokens": stats["output_tokens"],
            "siaga.tool_calls": stats["tool_calls"],
            "siaga.duplicate_tool_calls": stats["duplicate_tool_calls"],
        })
    stats["spans"] = [dict(s) for s in tracing.LOCAL_SPANS]
    tracing.LOCAL_SPANS.clear()
    return stats
