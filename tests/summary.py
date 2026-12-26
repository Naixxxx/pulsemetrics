"""Verify completed Locust runs using the final aggregate, not a periodic sample."""

import json
import re
import sys
from pathlib import Path


def phase(directory, target):
    # Locust may stop between CSV flushes. Both terminal tables include the
    # final request count, so cross-check them before reporting a phase.
    log = (directory / f"load-{target}.log").read_text()
    rows = [line.split() for line in log.splitlines() if line.strip().startswith("Aggregated ")]
    if len(rows) < 2 or "Shutting down (exit code" not in log:
        raise ValueError(f"incomplete Locust log for {target}")
    stats, percentiles = rows[-2:]
    total = int(stats[1])
    failed = int(stats[2].split("(")[0])
    if total != int(percentiles[-1]):
        raise ValueError("inconsistent Locust totals")
    header = next(line for line in log.splitlines() if "# reqs" in line and "95%" in line)
    latency = dict(zip(re.findall(r"[\d.]+%", header), percentiles[1:-1], strict=True))
    if not total:
        raise ValueError(f"no requests in phase {target}")
    success_ratio = (total - failed) / total
    success_rps = float(stats[-2]) * success_ratio
    p95 = float(latency["95%"])
    return {
        "target_rps": target,
        "requests": total,
        "failed": failed,
        "success_pct": round(success_ratio * 100, 4),
        "success_rps": round(success_rps, 2),
        "p95_ms": p95,
        "p99_ms": float(latency["99%"]),
        "passed": (success_rps >= (495 if target == 500 else 1000)
                   and success_ratio >= 0.99 and p95 < 50),
    }


if __name__ == "__main__":
    directory = Path(sys.argv[1] if len(sys.argv) > 1 else ".local")
    results = [phase(directory, target) for target in (500, 1250)]
    print(json.dumps(results, indent=2))
    if not all(r["passed"] for r in results):
        sys.exit("RPS, success rate or latency is outside the target range")
