"""Sentry Agent Tracing, manual instrumentation (no framework to auto-hook).

Span tree per run:
  gen_ai.invoke_agent  (invoke_agent Siaga)
  +- gen_ai.chat       (chat <model>)          model calls + token usage
  +- gen_ai.execute_tool (execute_tool <name>) tool calls
  +- gen_ai.chat ...

Works with sentry-sdk 3.x. Without SENTRY_DSN it still records spans
locally so the demo replay and the eval numbers exist offline; with a DSN
the same spans go to Sentry Explore -> Agents (Conversations/Traces).
"""
from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import contextmanager

try:
    import sentry_sdk
except ImportError:  # pragma: no cover
    sentry_sdk = None

LOCAL_SPANS: list[dict] = []


def init_sentry() -> bool:
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn or sentry_sdk is None:
        return False
    sentry_sdk.init(
        dsn=dsn,
        traces_sample_rate=1.0,
        environment=os.environ.get("SIAGA_ENV", "challenge"),
        release="siaga-agent@1.0.0",
    )
    return True


def set_conversation(conversation_id: str) -> None:
    if sentry_sdk is not None and os.environ.get("SENTRY_DSN"):
        try:
            sentry_sdk.new_trace()  # one trace per run, not per process
        except Exception:
            pass
        try:
            sentry_sdk.ai.set_conversation_id(conversation_id)
        except Exception:
            pass


@contextmanager
def span(op: str, name: str, attributes: dict | None = None):
    """One gen_ai span in Sentry + one local record for the replay demo."""
    record = {"op": op, "name": name, "attributes": dict(attributes or {}),
              "started_at": time.time(), "duration_ms": None, "status": "ok"}
    LOCAL_SPANS.append(record)
    sentry_span = None
    if sentry_sdk is not None and os.environ.get("SENTRY_DSN"):
        # sentry-sdk 3.x: start_span(name=..., attributes={...}); the op
        # travels as the "sentry.op" attribute (no op= kwarg anymore).
        attrs = {"sentry.op": op}
        for k, v in record["attributes"].items():
            attrs[k] = v if isinstance(v, (str, int, float, bool)) else json.dumps(v)
        sentry_span = sentry_sdk.start_span(name=name, attributes=attrs)
        sentry_span.__enter__()
    try:
        yield record
    except Exception as exc:
        record["status"] = "error"
        record["attributes"]["error"] = f"{type(exc).__name__}: {exc}"
        if sentry_span is not None:
            sentry_span.set_attribute("error.type", type(exc).__name__)
        raise
    finally:
        record["duration_ms"] = round((time.time() - record["started_at"]) * 1000, 1)
        if sentry_span is not None:
            for k, v in record["attributes"].items():
                sentry_span.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else json.dumps(v))
            sentry_span.__exit__(None, None, None)


def capture_tool_error(exc: Exception, tool: str) -> None:
    if sentry_sdk is not None and os.environ.get("SENTRY_DSN"):
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("siaga.tool", tool)
            sentry_sdk.capture_exception(exc)


def flush() -> None:
    if sentry_sdk is not None and os.environ.get("SENTRY_DSN"):
        sentry_sdk.flush(timeout=10)


def new_conversation_id() -> str:
    return f"siaga-{uuid.uuid4().hex[:12]}"
