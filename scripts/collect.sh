#!/usr/bin/env bash
# Merge downloaded artifacts into results/raw, void blocks over void_fraction, regenerate the tables:
#   scripts/collect.sh STAGE DIR...        STAGE cal, s1 or quick; each DIR a block artifact (raw/) or a campaign one (results/raw/)
#   SEEDS=K scripts/collect.sh ...         a smoke campaign that ran only K seeds per arm (kept in results/quick/)
# campaign.yml's collect job runs this on its block artifacts; locally, on a downloaded campaign artifact:
#   gh run download RUN_ID -n campaign-cal-RUN_ID -D ../campaign && scripts/collect.sh cal ../campaign
# A file already in results/raw is never overwritten (matrix/plan.py:merge). PYTHON=python runs another interpreter.
set -euo pipefail
[ $# -ge 1 ] || { echo "usage: $0 cal|s1|quick DIR..." >&2; exit 2; }
stage=$1
shift
dirs=()
for d in "$@"; do
  dirs+=("$(cd "$d" && pwd)")  # absolute: the merge runs from the repo root
done
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
"$PY" -m matrix.plan collect "$stage" ${SEEDS:+--seeds "$SEEDS"} "${dirs[@]}"
# quick and smoke (SEEDS=K) runs live in results/quick/, which the tables never read
[ "$stage" = quick ] || [ -n "${SEEDS:-}" ] || PYTHON=$PY bash report/report.sh --write
