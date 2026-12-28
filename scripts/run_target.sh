#!/usr/bin/env bash
set -euo pipefail
repo_root="$(cd "$(dirname "$0")/.." && pwd)"
patch="${1:-}"
base_patch="${2:-}"
tmp="$(mktemp -d)"
cp -a "$repo_root/starter/." "$tmp/"
git -C "$tmp" init -q
if [ -n "$base_patch" ]; then
  git -C "$tmp" apply --whitespace=nowarn "$repo_root/$base_patch"
fi
if [ -n "$patch" ]; then
  git -C "$tmp" apply --whitespace=nowarn "$repo_root/$patch"
fi
export TARGET_DIR="$tmp"
export WEB_PORT="0"
proj="mendpaw-eval-$$"
compose_file="$repo_root/docker-compose.yml"
cleanup() {
  docker compose -p "$proj" -f "$compose_file" down -v >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT
docker compose -p "$proj" -f "$compose_file" up -d --build web
docker compose -p "$proj" -f "$compose_file" --profile test run --rm verifier