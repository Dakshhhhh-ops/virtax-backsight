#!/usr/bin/env bash
# Runs N trials of one row on one arm and release: scripts/run-row.sh ROW ARM RELEASE N
# Seeds are the first N of prereg/seeds.txt, as the runner uses them, so any arm's trial k has the same schedule.
# FIRST=K starts at line K (0-based) of the seeds, so a block of the campaign (matrix/plan.py) runs its own seeds;
# NO_INSTALL=1 uses the cluster already up; IMAGE=REF is the probe image (overrides matrix/run.yaml's);
# RUN=FILE another run configuration; PREREG=FILE other checker thresholds (default prereg/prereg.yaml).
set -euo pipefail
[ $# -eq 4 ] || { echo "usage: $0 ROW ARM RELEASE N" >&2; exit 2; }
row=${1#\#} arm=$2 release=${3#v} n=$4
[[ ${FIRST:-0} =~ ^[0-9]+$ ]] || { echo "FIRST must be a seed line number" >&2; exit 2; }
cd "$(dirname "$0")/.."
# awk, not tail | head: head's early exit can kill tail with SIGPIPE, which pipefail turns into a failed run
seeds=$(grep -v '^#' prereg/seeds.txt | tr -s ' \n' '\n' | sed '/^$/d' | awk -v a=$((10#${FIRST:-0})) -v n="$n" 'NR > a && NR <= a + n' | paste -sd, -)
[ -n "$seeds" ] && [ "$(echo "$seeds" | tr ',' '\n' | wc -l)" -eq "$n" ] || { echo "prereg/seeds.txt has fewer than $n seeds from line ${FIRST:-0}" >&2; exit 2; }
exec python3 -m matrix.runner ${PREREG:+--prereg "$PREREG"} ${RUN:+--run "$RUN"} ${IMAGE:+--image "$IMAGE"} ${NO_INSTALL:+--no-install} trial --row "$row" --arm "$arm" --release "$release" --seeds "$seeds"
