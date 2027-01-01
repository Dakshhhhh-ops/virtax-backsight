#!/usr/bin/env bash
# Runs N trials of one row on one arm and release: scripts/run-row.sh ROW ARM RELEASE N
# Seeds are the first N of prereg/seeds.txt, as the runner uses them, so any arm's trial k has the same schedule.
# NO_INSTALL=1 uses the cluster already up; IMAGE=REF is the probe image (overrides matrix/run.yaml's);
# RUN=FILE another run configuration; PREREG=FILE other checker thresholds (default prereg/prereg.yaml).
set -euo pipefail
[ $# -eq 4 ] || { echo "usage: $0 ROW ARM RELEASE N" >&2; exit 2; }
row=${1#\#} arm=$2 release=${3#v} n=$4
cd "$(dirname "$0")/.."
seeds=$(grep -v '^#' prereg/seeds.txt | tr -s ' \n' '\n' | sed '/^$/d' | head -n "$n" | paste -sd, -)
[ "$(echo "$seeds" | tr ',' '\n' | wc -l)" -eq "$n" ] || { echo "prereg/seeds.txt has fewer than $n seeds" >&2; exit 2; }
exec python3 -m matrix.runner ${PREREG:+--prereg "$PREREG"} ${RUN:+--run "$RUN"} ${IMAGE:+--image "$IMAGE"} ${NO_INSTALL:+--no-install} trial --row "$row" --arm "$arm" --release "$release" --seeds "$seeds"
