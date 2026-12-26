#!/usr/bin/env bash
set -euo pipefail
export REDIS_ADDR=127.0.0.1:16381 HTTP_ADDR=127.0.0.1:18081 PPROF=1
url="http://$HTTP_ADDR"
out=${OUT:-.local}
mkdir -p "$out"
cleanup() {
  if [[ -n ${api_pid:-} ]]; then kill "$api_pid" 2>/dev/null || true; wait "$api_pid" || true; fi
  kill "$redis_pid" 2>/dev/null || true
  wait "$redis_pid" || true
}
redis-server --bind 127.0.0.1 --port 16381 --save '' --appendonly no \
  --maxmemory 96mb --maxmemory-policy volatile-lru > "$out/redis.log" 2>&1 &
redis_pid=$!
trap cleanup EXIT
.local/pulse > "$out/api.log" 2>&1 &
api_pid=$!
curl -fs --retry 5 --retry-connrefused --retry-delay 1 "$url/readyz" || {
  cat "$out/api.log" "$out/redis.log" >&2
  exit 1
}
kill -0 "$redis_pid" "$api_pid"
if [[ ${AB_TEST:-0} == 1 ]]; then
  ab -k -l -c 16 -n 60000 -p tests/event.json -T application/json \
    "$url/metrics?source=10" 2>&1 | tee "$out/ab.log"
else
  python3 tests/check.py quality "$url" --out "$out"
  python3 tests/check.py cache "$url" --out "$out"
fi
if [[ ${LOAD_TEST:-0} == 1 ]]; then
  if [[ ${PROFILE:-0} == 1 ]]; then
    curl -fsS 'http://127.0.0.1:6060/debug/pprof/profile?seconds=25' -o "$out/cpu.pprof" &
    profiler=$!
  fi
  bash tests/load.sh "$url"
  if [[ -n ${profiler:-} ]]; then
    wait "$profiler"
    go tool pprof -top -nodecount=20 .local/pulse "$out/cpu.pprof" > "$out/pprof-top.txt"
  fi
fi
curl -fsS "$url/metrics" > "$out/metrics.txt"
