#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p evidence/kind
export KUBECONFIG="$PWD/evidence/kind/kubeconfig"
export KIND_EXPERIMENTAL_DOCKER_NETWORK=pulsemetrics-kind
docker network inspect "$KIND_EXPERIMENTAL_DOCKER_NETWORK" >/dev/null 2>&1 || docker network create "$KIND_EXPERIMENTAL_DOCKER_NETWORK"
if ! docker inspect pulsemetrics-control-plane >/dev/null 2>&1; then
  kind create cluster --name pulsemetrics --config deploy/kind.yaml --kubeconfig "$KUBECONFIG" --wait 120s
else
  kind export kubeconfig --name pulsemetrics --kubeconfig "$KUBECONFIG"
fi
kubectl --context kind-pulsemetrics get nodes -o wide
