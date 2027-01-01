#!/usr/bin/env bash
# One command from repo data to final.mp4 + 720p copy:   bash video/build.sh [--recapture S4a,S4b]
# facts -> narration lines -> voice takes (cached) -> timeline -> captions -> (re)capture -> render -> music/sfx -> mix -> QA
set -euo pipefail
V="$(cd "$(dirname "$0")" && pwd)"; cd "$V"
SK="$HOME/.claude/skills/hackathon-video/scripts"
PY="$HOME/.venvs/tts/Scripts/python"; [ -x "$PY" ] || PY="$HOME/.venvs/tts/bin/python"
python facts.py > /dev/null
python lines.py
"$PY" "$SK/tts_takes.py" narration/lines.json --seeds 3 --out narration/takes
python slow.py narration/takes narration/takes_slow
python "$SK/vo_timeline.py" narration/lines.json narration/takes_slow --film film/film.json --write --out narration
if [ "${1:-}" = "--recapture" ]; then node capture.mjs shots.json --only "$2"; fi
mkdir -p film/src/data film/public/captures
cp data/facts.json narration/timeline.json film/src/data/
for f in captures/*.events.json; do cp "$f" film/src/data/; done
for f in captures/*.mp4; do cp "$f" film/public/captures/; done
"$PY" "$SK/captions.py" narration/vo_full.wav narration/script.txt --out narration/captions
(cd film && npx remotion render src/index.ts Film out/film.mp4 --codec=h264 --crf=16 --pixel-format=yuv420p --color-space=bt709 --muted)
python score.py narration/timeline.json audio/music.wav
python "$SK/sfx_synth.py" kit audio/kit > /dev/null 2>&1 || true
python sfx.py narration/timeline.json audio/sfx.wav
python "$SK/mix.py" mix.json --mux film/out/film.mp4 final.mp4
ffmpeg -v error -y -i final.mp4 -vf scale=1280:720 -c:v libx264 -crf 27 -preset slow -c:a aac -b:a 128k final_720p.mp4
python "$SK/qa_video.py" final.mp4 --limit 179
