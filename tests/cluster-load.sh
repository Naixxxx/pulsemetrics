#!/usr/bin/env bash
# From the project root: LOAD_TEST=1 nix-shell --run 'bash tests/cluster-load.sh'
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export KUBECONFIG="$PWD/evidence/kind/kubeconfig"
host=http://127.0.0.1:18080
prom="http://127.0.0.1:${PROM_PORT:-19090}"
grafana="http://127.0.0.1:${GRAFANA_PORT:-13000}"
wait_seconds=${WAIT_SECONDS:-90}
[[ $wait_seconds =~ ^[0-9]+$ && ${PROM_PORT:-19090} =~ ^[0-9]+$ && ${GRAFANA_PORT:-13000} =~ ^[0-9]+$ ]]
for tool in locust kubectl jq curl python3; do command -v "$tool" >/dev/null; done
mkdir -p tests/cluster-runs
out=$(mktemp -d "tests/cluster-runs/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
printf 'Evidence: %s\n' "$out"
stamp() { date -u +%FT%TZ; }
note() { printf '%s %s\n' "$(stamp)" "$*" >> "$out/status.log"; }
k=(kubectl --kubeconfig "$KUBECONFIG" --request-timeout=4s)
http=(curl -q --noproxy '*' -fsS --max-time 4)
until_time=$((SECONDS + wait_seconds))
while :; do
    code=$("${http[@]}" -o /dev/null -w '%{http_code}' "$host/readyz" 2>/dev/null) || :
    if [[ $code == 204 && -s $KUBECONFIG ]] && "${k[@]}" get --raw=/readyz >/dev/null 2>&1; then break; fi
    note "waiting: app HTTP $code; dedicated kubeconfig present: $(test -s "$KUBECONFIG" && printf yes || printf no)"
    if (( SECONDS >= until_time )); then note 'blocked: readiness timeout; no load sent'; exit 2; fi
    sleep 3
done

snapshot() {
    local dir="$out/$(date -u +%Y%m%dT%H%M%S)-$1"
    mkdir "$dir"
    for resource in hpa deployments pods; do
        "${k[@]}" get "$resource" -A > "$dir/$resource.txt" 2>/dev/null || note "unavailable: $dir/$resource"
    done
    "${k[@]}" top pods -A --containers > "$dir/cpu.txt" 2>/dev/null || note "unavailable: $dir/cpu"
    # Keep useful target health, not scrape URLs, discovered labels or credentials.
    "${http[@]}" "$prom/api/v1/targets?state=active" 2>/dev/null | jq -e '[.data.activeTargets[] | {job:.labels.job,health,lastScrape}]' > "$dir/targets.json" || note "unavailable: $dir/targets"
    "${http[@]}" "$prom/api/v1/alerts" 2>/dev/null | jq -e '[.data.alerts[] | {name:.labels.alertname,state,activeAt}]' > "$dir/alerts.json" || note "unavailable: $dir/alerts"
    "${http[@]}" -G --data-urlencode 'query=sum by(status)(rate(pulse_http_requests_total{route="ingest"}[1m]))' "$prom/api/v1/query" 2>/dev/null | jq -e '.data.result | select(length>0)' > "$dir/ingest-rps-by-status.json" || note "unavailable: $dir/ingest-rps-by-status"
}

exec 9>tests/cluster-runs/.lock
flock -n 9 || { note 'blocked: another runner holds lock'; exit 2; }
for spec in "prometheus ${PROM_PORT:-19090}:9090" "grafana ${GRAFANA_PORT:-13000}:3000"; do
    read -r svc ports <<< "$spec"
    "${k[@]}" -n pulsemetrics port-forward "svc/$svc" "$ports" --address=127.0.0.1 > "$out/$svc-forward.log" 2>&1 &
    forwards+=("$!")
done
trap 'kill "${forwards[@]}" 2>/dev/null || :' EXIT
sleep 1
snapshot before
(while :; do sleep 15; snapshot sample; done) &
sampler=$!
trap 'kill "$sampler" "${forwards[@]}" 2>/dev/null || :; wait "$sampler" 2>/dev/null || :' EXIT
trap 'exit 130' INT TERM
start=$(date +%s)
rc=0
for users in 50 125; do
    prefix="$out/load-$((users*10))"
    note "start: $users users, 301 seconds"
    locust -f tests/locustfile.py --headless -H "$host" -u "$users" -r "$users" \
        --reset-stats --only-summary -t 301s --csv "$prefix" --csv-full-history > "$prefix.log" 2>&1 || rc=1
    note "end: $users users"
done
end=$(date +%s)
snapshot after
python3 tests/summary.py "$out" > "$out/summary.json" || rc=1
for uid in pulse-traffic pulse-analytics pulse-resources; do
    img="$out/$uid.png"
    if "${http[@]}" --max-time 30 "$grafana/render/d/$uid/dashboard?from=${start}000&to=${end}000&width=1600&height=1800" -o "$img.tmp" 2>/dev/null &&
        [[ $(od -An -tx1 -N8 "$img.tmp" | tr -d ' \n') == 89504e470d0a1a0a && $(od -An -tx1 -j16 -N8 "$img.tmp" | tr -d ' \n') == 0000064000000708 ]]; then
        mv "$img.tmp" "$img"
    else
        rm -f "$img.tmp"
        note "no PNG available: $uid"
    fi
done
note "load result: exit $rc; see summary.json and availability notes"
exit "$rc"
