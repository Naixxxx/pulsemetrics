#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out=evidence/kind
k=(kubectl --kubeconfig "$out/kubeconfig" --context kind-pulsemetrics -n pulsemetrics)
"${k[@]}" wait --for=condition=Available deployments --all --timeout=120s
"${k[@]}" wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=90s
"${k[@]}" wait --for=condition=ScalingActive hpa/pulsemetrics --timeout=90s
{
  date -u
  "${k[@]}" get nodes -o wide
  "${k[@]}" get deploy,svc,ingress,hpa,pods -o wide
  "${k[@]}" top pods
  "${k[@]}" get apiservice v1beta1.metrics.k8s.io
  "${k[@]}" exec deploy/redis -- redis-cli ping
  curl -fsS --max-time 5 -D - http://127.0.0.1:18080/readyz
} | tee "$out/status.txt"
proxy=/api/v1/namespaces/pulsemetrics/services
for endpoint in targets rules alertmanagers; do
  "${k[@]}" get --raw "$proxy/prometheus:9090/proxy/api/v1/$endpoint" > "$out/$endpoint.json"
done
"${k[@]}" get --raw "$proxy/grafana:3000/proxy/api/search?type=dash-db" > "$out/dashboards.json"
"${k[@]}" get --raw "$proxy/grafana:3000/proxy/api/datasources/uid/pulse-prometheus/health" > "$out/datasource-health.json"
"${k[@]}" get --raw "$proxy/alertmanager:9093/proxy/api/v2/status" > "$out/alertmanager-status.json"
jq -e '([.data.activeTargets[].labels.job]|unique|sort)==["cadvisor","kube-state-metrics","pulsemetrics"] and all(.data.activeTargets[];.health=="up")' "$out/targets.json"
jq -e 'any(.data.groups[].rules[];.name=="PulseAnomalyBurst" and .health=="ok")' "$out/rules.json"
jq -e '.data.activeAlertmanagers|length>0' "$out/alertmanagers.json"
jq -e 'map(.uid)|sort==["pulse-analytics","pulse-resources","pulse-traffic"]' "$out/dashboards.json"
jq -e '.status=="OK"' "$out/datasource-health.json"
