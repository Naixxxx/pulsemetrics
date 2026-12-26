#!/usr/bin/env bash
set -euo pipefail
url=${1:-http://127.0.0.1:8080}
out=${OUT:-.local}
mkdir -p "$out"
for users in 50 125; do
  duration=${STEADY:-301s}
  if [[ $users == 125 ]]; then duration=${PEAK:-61s}; fi
  prefix="$out/load-$((users*10))"
  locust -f tests/locustfile.py --headless -H "$url" -u "$users" -r "$users" \
    --reset-stats --only-summary -t "$duration" --csv "$prefix" --csv-full-history \
    2>&1 | tee "$prefix.log"
done
