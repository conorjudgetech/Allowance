#!/usr/bin/env bash
set -euo pipefail
root="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
allowed="$(grep -Ev '^\s*(#|$)' "$root/allowed-resources.txt" | sort -u)"
allowed_providers="hashicorp/azurerm hashicorp/random"
status=0

while IFS= read -r line; do
  file="${line%%:*}"; type="$(sed -E 's/.*resource[[:space:]]+"([^"]+)".*/\1/' <<<"$line")"
  if ! grep -qx "$type" <<<"$allowed"; then
    echo "NOT ALLOWED: resource type '$type' in ${file#"$root"/}"; status=1
  fi
done < <(grep -rnE --include='*.tf' '^[[:space:]]*resource[[:space:]]+"' "$root" --exclude-dir=.terraform || true)

while IFS= read -r line; do
  src="$(sed -E 's/.*source[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/' <<<"$line")"
  if ! grep -qw "$src" <<<"$allowed_providers"; then
    echo "NOT ALLOWED: provider '$src' in ${line%%:*}"; status=1
  fi
done < <(grep -rnE --include='*.tf' '^[[:space:]]*source[[:space:]]*=' "$root" --exclude-dir=.terraform || true)

if grep -rqE --include='*.tf' '^[[:space:]]*module[[:space:]]+"' "$root" --exclude-dir=.terraform; then
  echo "NOT ALLOWED: module blocks (they hide resource types from this check)"; status=1
fi

[ "$status" -eq 0 ] && echo "Allow-list check passed: every resource type and provider is allowed."
exit "$status"
