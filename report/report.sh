#!/usr/bin/env bash
# Regenerate results/tables/*.md and README.md's Results section from results/ and prereg/,
# and fail if what is committed differs.
#   report/report.sh           check only (CI)
#   report/report.sh --write   overwrite results/tables and README.md's Results section
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
if [ "${1:-}" = "--write" ]; then
  "$PY" -m report.tables
  "$PY" -m report.sequential >/dev/null
  "$PY" -m report.heldout >/dev/null
  "$PY" -m report.exploratory >/dev/null
  "$PY" -m report.blocks >/dev/null
  exit 0
fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
"$PY" -m report.tables --out "$tmp" --readme-out "$tmp/README.full"
"$PY" -m report.sequential --out "$tmp/sequential.md" >/dev/null
"$PY" -m report.heldout --out "$tmp/heldout.md" >/dev/null
"$PY" -m report.exploratory --out "$tmp/exploratory.md" >/dev/null
"$PY" -m report.blocks --out "$tmp/blocks.md" >/dev/null
status=0
if ! diff -u README.md "$tmp/README.full"; then
  echo "README.md Results section differs from what results/ regenerates" >&2
  status=1
fi
for f in "$tmp"/*.md; do
  name=$(basename "$f")
  if ! diff -u "results/tables/$name" "$f"; then
    echo "results/tables/$name differs from what results/ regenerates" >&2
    status=1
  fi
done
for f in results/tables/*.md; do
  [ -e "$f" ] || continue
  case $(basename "$f") in baseline.md|linearizability.md|mutation_real.md|reach.md|margins.md|walk_revised.md|walkf.md|storehang.md|storehang2.md) continue;; esac  # made from the full histories (recheck.yml, report.walk_revised, report.walkf, report.storehang), not from results/
  [ -e "$tmp/$(basename "$f")" ] || { echo "$f is committed but no longer generated" >&2; status=1; }
done
[ $status -eq 0 ] && echo "tables match results/"
exit $status
