#!/usr/bin/env python3
"""Turn runs/results.json into docs/data.js for the static demo replay."""
import json
import pathlib

root = pathlib.Path(__file__).parent
data = json.loads((root / "runs" / "results.json").read_text())
# strip span payloads: the demo needs verdicts + numbers, not raw traces
for row in data["rows"]:
    row.pop("spans", None)
(root / "docs" / "data.js").write_text(
    "window.SIAGA_DATA = " + json.dumps(data) + ";\n")
print("wrote docs/data.js")
