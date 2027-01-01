#!/usr/bin/env bash
# Replays one seed's schedule on a release: scripts/replay.sh SEED RELEASE [ROW] [ARM]
# ROW may also come from $ROW; a seed alone does not name the workload. Output goes to results/raw/replay/.
set -euo pipefail
[ $# -ge 2 ] || { echo "usage: $0 SEED RELEASE [ROW] [ARM]" >&2; exit 2; }
seed=$1 release=${2#v} row=${3:-${ROW:?give ROW as the 3rd argument or in \$ROW}} arm=${4:-P}
cd "$(dirname "$0")/.."
exec python3 -m matrix.runner ${NO_INSTALL:+--no-install} replay --seed "$seed" --release "$release" --row "${row#\#}" --arm "$arm"
