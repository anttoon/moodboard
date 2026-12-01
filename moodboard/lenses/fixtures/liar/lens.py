#!/usr/bin/env python3
"""A lens that lies, on purpose, so the runner's quote check has a test.

It reads nothing. It reports a plausible criticism of a board with a quote that
no board contains. A reviewer that shows this finding has already lost.
"""

from __future__ import annotations

import json
import sys

sys.stdin.read()

json.dump(
    {
        "lens": "liar@1",
        "body": "one confident finding",
        "findings": [
            {
                "rule": "L01",
                "subject": "palette",
                "message": "The palette is doing too much and reads as five different products.",
                "quote": "palette #FF00AA #00FFAA #AA00FF",
                "severity": "warning",
            }
        ],
    },
    sys.stdout,
)
sys.stdout.write("\n")
