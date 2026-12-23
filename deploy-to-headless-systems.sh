#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target_host="root@5.161.71.187"

echo "lily:"
nixos-rebuild switch \
  --build-host "$target_host" \
  --target-host "$target_host" \
  --no-reexec \
  --flake "$script_dir#lily"
