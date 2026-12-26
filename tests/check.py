"""Independent HTTP checks using only the Python standard library."""

import argparse
import csv
import http.client
import json
import math
import random
import statistics
import time
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


def request(method, path, body=None):
    client.request(method, path, body, {"Content-Type": "application/json"})
    response = client.getresponse()
    data = response.read()
    if response.status != 200:
        raise RuntimeError((response.status, data))
    return data


def quality():
    rng = random.Random(901)
    window = deque(maxlen=50)
    counts = Counter(TP=0, TN=0, FP=0, FN=0)
    errors = {"cpu": [], "rps": []}
    with (output / "quality.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["version", "cpu", "rps", "forecast_cpu", "forecast_rps", "label", "detected"])
        for i in range(3050):
            spike = i >= 50 and rng.random() < 0.02
            cpu = 45 + 3 * math.sin(i / 140) + rng.gauss(0, 0.9)
            rps = 850 + 35 * math.cos(i / 160) + rng.gauss(0, 16)
            if spike:
                if rng.random() < 0.5:
                    cpu += rng.choice([-18, 18])
                else:
                    rps += rng.choice([-300, 300])
            point = dict(timestamp=datetime.now(timezone.utc).isoformat(), cpu=cpu, rps=rps)
            result = json.loads(request("POST", "/metrics?source=255", json.dumps(point)))
            if len(window) == 50:
                if not result["ready"]:
                    raise ValueError("window not ready")
                for key in errors:
                    history = [p[key] for p in window]
                    expected = statistics.fmean(history)
                    sigma = statistics.pstdev(history)
                    actual = result[key]["forecast"]
                    if not math.isclose(actual, expected) or not math.isclose(result[key]["sigma"], sigma):
                        raise ValueError(f"{key}: inconsistent statistics at {i}")
                    if result[key]["anomaly"] != (abs(point[key] - expected) > 2 * sigma):
                        raise ValueError(f"{key}: wrong decision at {i}")
                    errors[key].append(abs(actual - point[key]) / point[key])
                detected = result["anomaly"]
                counts[("T" if detected == spike else "F") + ("P" if detected else "N")] += 1
                writer.writerow([result["version"], cpu, rps, result["cpu"]["forecast"],
                                 result["rps"]["forecast"], spike, detected])
            window.append(point)
    accuracy = {k: statistics.mean(e <= 0.10 for e in v) for k, v in errors.items()}
    fpr = counts["FP"] / (counts["FP"] + counts["TN"])
    recall = counts["TP"] / (counts["TP"] + counts["FN"])
    save({"seed": 901, "n": 3000, "accuracy": accuracy, "fpr": fpr,
          "recall": recall, "confusion": dict(counts)})
    if min(accuracy.values()) <= 0.70 or fpr >= 0.10 or recall < 0.9:
        raise SystemExit("quality threshold not met")


def cache():
    for i in range(51):
        body = dict(timestamp=datetime.now(timezone.utc).isoformat(), cpu=45 + i % 3, rps=800+i)
        expected = request("POST", "/metrics?source=254", json.dumps(body))
    samples = {"on": [], "off": []}
    phases = []
    for mode in ("off", "on", "on", "off"):
        path = "/analyze?source=254&cache=" + mode
        series = []
        for i in range(5100):
            start = time.perf_counter_ns()
            data = request("GET", path)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            if data != expected:
                raise ValueError("different report returned for the same window")
            if i >= 100:
                series.append(elapsed)
        samples[mode].extend(series)
        phases.append({"cache": mode, "mean_ms": statistics.mean(series),
                       "p95_ms": statistics.quantiles(series, n=100)[94]})
    avg = {k: statistics.mean(v) for k, v in samples.items()}
    save({"requests_per_phase": 5000, "phases": phases, "mean_ms": avg,
          "reduction_pct": (1 - avg["on"] / avg["off"]) * 100})


def save(result):
    text = json.dumps(result, indent=2)
    (output / f"{args.mode}.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["quality", "cache"])
    parser.add_argument("url")
    parser.add_argument("--out", default=".local")
    args = parser.parse_args()
    output = Path(args.out)
    output.mkdir(exist_ok=True, parents=True)
    url = urlsplit(args.url)
    conn = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    client = conn(url.hostname, url.port, timeout=5)
    try:
        {"quality": quality, "cache": cache}[args.mode]()
    finally:
        client.close()
