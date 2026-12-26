#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 deploy/resources.py | yq -p=json -o=yaml -P '.' -
