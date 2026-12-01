"""Deterministic HITL classifier eval.

This is not a unit test: it measures the safety gate's routing quality against a
small reviewed case set, and prints a confusion summary an owner can inspect.
It never calls an LLM, so it is safe to run in CI or before a release.

    python backend/eval/run_hitl_eval.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.agent.hitl import classify  # noqa: E402

CASES = Path(__file__).resolve().parent / "cases" / "hitl_cases.json"


def main() -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    mismatches = []
    confusion = Counter()
    for case in cases:
        actual = classify(case["message"])
        expected = case.get("expected")
        confusion[(expected, actual)] += 1
        if actual != expected:
            mismatches.append((case["message"], expected, actual))

    total = len(cases)
    passed = total - len(mismatches)
    print(f"HITL eval: {passed}/{total} matched")
    for (expected, actual), count in sorted(
        confusion.items(), key=lambda item: (str(item[0][0]), str(item[0][1]))
    ):
        print(f"  expected={expected!s:<12} actual={actual!s:<12} {count}")

    if mismatches:
        print("\nMismatches:")
        for message, expected, actual in mismatches:
            print(f"  - {message!r}: expected={expected!r} actual={actual!r}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
