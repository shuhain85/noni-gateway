#!/usr/bin/env bash
# Run as the existing unprivileged development user. No network arguments.
set -euo pipefail
[[ $EUID -ne 0 && $# -eq 0 ]] || { echo 'Run as your normal user without arguments.' >&2; exit 2; }
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
export PATH="$HOME/.blood/bin:/usr/lib/llvm-16/bin:$PATH"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
blood build -o "$work/noni-gateway"
sudo bash deploy/install-test-router.sh "$work/noni-gateway"
sudo bash deploy/update-route-storage.sh
