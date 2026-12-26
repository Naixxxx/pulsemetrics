#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash deploy/bootstrap.sh
export KUBECONFIG="$PWD/evidence/kind/kubeconfig"
k=(kubectl --context kind-pulsemetrics)
images=(pulsemetrics:local redis:7.4-alpine nginx/nginx-ingress:5.3.0 registry.k8s.io/metrics-server/metrics-server:v0.8.0 prom/prometheus:v3.10.0 prom/alertmanager:v0.30.1 registry.k8s.io/kube-state-metrics/kube-state-metrics:v2.18.0 grafana/grafana:12.3.1)
for image in "${images[@]}"; do
  if ! docker image inspect "$image" >/dev/null 2>&1; then
    if [[ $image == pulsemetrics:local ]]; then
      printf 'Build pulsemetrics:local with make image first.\n' >&2
      exit 1
    fi
    docker pull "$image"
  fi
done
kind load docker-image --name pulsemetrics "${images[@]}"
"${k[@]}" apply -f deploy/metrics-server.yaml
"${k[@]}" apply -f deploy/resources.yaml
