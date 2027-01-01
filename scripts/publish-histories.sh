#!/usr/bin/env bash
# Publish one campaign stage's full histories as assets of a GitHub Release, where judges download and recheck them:
#   scripts/publish-histories.sh STAGE [RAW]        STAGE cal, s1 or quick; RAW defaults to results/raw
#   DRY_RUN=1 scripts/publish-histories.sh ...      everything but the upload (assets stay in dist/<tag>/)
# Git holds only each trial's verdict, env stamp and the tables; the histories live in release `campaign-STAGE`:
#   1. every plain history under RAW is finalized (python3 -m store.history finalize: compact + gzip, in place);
#   2. every history must give its committed <seed>.verdict.json again (python3 -m store.history verify), or
#      nothing is published;
#   3. one tar per row and arm, <row>-<arm>.tar holding <row>/<arm>/<release>/<seed>.{jsonl.gz,env.json,verdict.json},
#      plus void.tar for voided blocks (results/raw/void/), each under GitHub's 2 GiB asset limit, and SHA256SUMS;
#   4. the release is created if missing and the assets are uploaded (replacing ones of the same name).
# A judge: gh release download campaign-s1 -p '2051-P.tar' && tar -xf 2051-P.tar -C results/raw &&
#          python3 -m store.history verify results/raw/2051/P
# Needs gh logged in with write access to the repository (GH_REPO=owner/name to publish to another).
set -euo pipefail
shopt -s nullglob
[ $# -ge 1 ] && [[ $1 =~ ^(cal|s1|quick)$ ]] || { echo "usage: $0 cal|s1|quick [RAW]" >&2; exit 2; }
stage=$1
cd "$(dirname "$0")/.."
raw=$(cd "${2:-results/raw}" && pwd)
PY=${PYTHON:-python3}
tag=campaign-$stage
dist=dist/$tag
limit=$((2 * 1024 * 1024 * 1024))

"$PY" -m store.history finalize "$raw" >/dev/null
out=$("$PY" -m store.history verify "$raw") || {
  grep -v ': verdict reproduced$' <<<"$out" >&2
  echo "a history does not give its committed verdict: nothing published" >&2
  exit 1
}
echo "$(grep -c ': verdict reproduced$' <<<"$out") histories give their committed verdicts again"

rm -rf "$dist"
mkdir -p "$dist"
pack() {  # pack NAME DIR...: every trial file under RAW/DIR... into dist/NAME.tar, paths relative to RAW
  local name=$1
  shift
  (cd "$raw" && find "$@" -type f \( -name '*.jsonl.gz' -o -name '*.env.json' -o -name '*.verdict.json' \) | sort) \
    >"$dist/$name.list"
  [ -s "$dist/$name.list" ] || { rm "$dist/$name.list"; return 0; }
  tar -cf "$dist/$name.tar" -C "$raw" -T "$dist/$name.list"  # not compressed again: the histories are gzip
  rm "$dist/$name.list"
  local size
  size=$(wc -c <"$dist/$name.tar")
  [ "$size" -lt "$limit" ] || { echo "$name.tar is $size bytes, over the 2 GiB asset limit: split it by release" >&2; exit 1; }
  echo "$name.tar $size bytes"
}
# only this stage's arms: an s1 tree also holds the calibration files, which release campaign-cal carries
case $stage in cal) arms='CAL' ;; s1) arms='P|F' ;; *) arms='[^/]+' ;; esac
for d in "$raw"/*/*/; do
  rel=${d#"$raw"/}
  rel=${rel%/}
  case $rel in void/* | replay/*) continue ;; esac
  [[ ${rel#*/} =~ ^($arms)$ ]] || continue
  pack "${rel//\//-}" "$rel"
done
voids=()
for d in "$raw"/void/*/; do  # a voided block is void/<row>-<arm>-<release>-b<k>-<id>
  b=$(basename "$d")
  [[ $b =~ ^[^-]+-($arms)- ]] && voids+=("void/$b")
done
[ ${#voids[@]} -gt 0 ] && pack void "${voids[@]}"
(cd "$dist" && sha256sum -- *.tar >SHA256SUMS)
ls "$dist"/*.tar >/dev/null 2>&1 || { echo "no histories under $raw" >&2; exit 1; }

[ -n "${DRY_RUN:-}" ] && { echo "dry run: assets in $dist, nothing uploaded"; exit 0; }
if ! gh release view "$tag" >/dev/null 2>&1; then
  gh release create "$tag" --title "Campaign stage $stage: full histories" --notes "Full histories of campaign stage \
$stage, one tar per row and arm (\`<row>/<arm>/<release>/<seed>.jsonl.gz\` with its env stamp and verdict), made by \
scripts/publish-histories.sh. Extract into results/raw and run \`python3 -m store.history verify results/raw\`: every \
history gives its committed verdict again. Format: docs/history-schema.md. SHA256SUMS lists every asset."
fi
gh release upload "$tag" "$dist"/*.tar "$dist/SHA256SUMS" --clobber
echo "published $(ls "$dist"/*.tar | wc -l) assets to release $tag"
