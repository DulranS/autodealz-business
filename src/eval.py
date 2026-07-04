"""
Evaluation harness for the Claude scoring node.

This is the difference between "the pipeline runs without crashing" (what
Sentry/CloudWatch-style logging tells you) and "the pipeline gives correct
answers" (what this tells you). Runs the scorer against a small labeled
dataset (tests/eval_dataset.json) and reports:

- Verdict accuracy: did strong_buy/watch/pass match the expected label?
- ROI bound compliance: did the numeric score land in the expected range?
- Red-flag recall: were the red flags a human would expect actually surfaced?
- Latency: p50/max per-call time, so a slow model change is visible before
  it ships, not discovered in production.

Run: python -m src.eval   (requires ANTHROPIC_API_KEY)
"""

import json
import time
from pathlib import Path
from statistics import median

from src.scorer import _score_one

_DATASET_PATH = Path(__file__).parent.parent / "tests" / "eval_dataset.json"


def _flag_recall(expected_keywords, actual_flags):
    """Fraction of expected keywords found (case-insensitive substring) in
    the model's actual red_flags list. 1.0 if no keywords were expected."""
    if not expected_keywords:
        return 1.0
    actual_text = " ".join(actual_flags).lower()
    hits = sum(1 for kw in expected_keywords if kw.lower() in actual_text)
    return hits / len(expected_keywords)


def run_eval(dataset_path: Path = _DATASET_PATH) -> dict:
    cases = json.loads(dataset_path.read_text())

    verdict_correct = 0
    roi_in_bounds = 0
    flag_recalls = []
    latencies = []
    failures = []

    for case in cases:
        listing = {
            "listing_id": "eval-" + case["listing"]["title"][:10],
            "source": "eval",
            **case["listing"],
        }

        start = time.perf_counter()
        result = _score_one(listing)
        latencies.append(time.perf_counter() - start)

        if result is None:
            failures.append(case["listing"]["title"])
            continue

        if result["verdict"] == case["expected_verdict"]:
            verdict_correct += 1

        lo = case.get("expected_min_roi", 0)
        hi = case.get("expected_max_roi", 100)
        if lo <= result["roi_score"] <= hi:
            roi_in_bounds += 1

        flag_recalls.append(_flag_recall(case.get("must_flag", []), result["red_flags"]))

    n = len(cases)

    report = {
        "total_cases": n,
        "scored_successfully": n - len(failures),
        "failures": failures,
        "verdict_accuracy": round(verdict_correct / n, 3),
        "roi_bound_compliance": round(roi_in_bounds / n, 3),
        "avg_red_flag_recall": round(sum(flag_recalls) / len(flag_recalls), 3) if flag_recalls else None,
        "latency_p50_sec": round(median(latencies), 2) if latencies else None,
        "latency_max_sec": round(max(latencies), 2) if latencies else None,
    }
    return report


if __name__ == "__main__":
    report = run_eval()
    print(json.dumps(report, indent=2))

    if report["verdict_accuracy"] < 0.8 or report["roi_bound_compliance"] < 0.8:
        print("\nEVAL FAILED: accuracy below 0.8 threshold.")
        raise SystemExit(1)
    print("\nEval passed threshold.")
